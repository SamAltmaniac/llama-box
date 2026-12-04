# llama-server on the host: local RTX 5070 (CUDA0) + the four 1070s in the
# Pascal microVM over RPC (RPC0..RPC3 — llama.cpp puts RPC devices first).
{ config, lib, pkgs, settings, ... }:
let
  cfg = config.services.llama-box;
  llm = settings.llm;
  p = settings.pascal;
  modelPath = "${llm.modelDir}/${llm.hfFile}";
  rpcEndpoint = "${p.guestAddr}:${toString p.rpcPort}";

  args = [
    "--model" modelPath
    "--host" "0.0.0.0"
    "--port" (toString llm.port)
    "--rpc" rpcEndpoint
    "--n-gpu-layers" "999"
    "--split-mode" "layer"
    "--flash-attn" "on"
    "--cache-type-k" "q8_0"
    "--cache-type-v" "q8_0"
    "--ctx-size" (toString llm.contextSize)
    "--parallel" "1"
    "--jinja"
  ]
  ++ lib.optionals llm.ngramTableOnGpu [
    # n-gram hash-embedding table; llama.cpp keeps it on CPU by default.
    "--override-tensor" "per_layer_token_embd=CUDA0"
  ]
  ++ lib.optionals (llm.tensorSplit != null) [ "--tensor-split" llm.tensorSplit ]
  ++ llm.extraArgs;

  waitForRpc = pkgs.writeShellScript "wait-for-rpc" ''
    for _ in $(seq 1 120); do
      ${pkgs.netcat-openbsd}/bin/nc -z ${p.guestAddr} ${toString p.rpcPort} && exit 0
      sleep 2
    done
    echo "rpc-server at ${rpcEndpoint} never came up" >&2
    exit 1
  '';
in
{
  options.services.llama-box.package = lib.mkOption {
    type = lib.types.package;
    # Host build: CUDA (default cudaPackages, sm_120 via nixpkgs.config) + RPC.
    default = pkgs.llamaPackages.llama-cpp.override {
      useCuda = true;
      useRpc = true;
    };
    description = "llama.cpp build used on the host.";
  };

  config = {
    systemd.tmpfiles.rules = [ "d ${llm.modelDir} 0755 root root -" ];

    # Downloads the GGUF once; skipped if the file is already there.
    systemd.services.llama-model-fetch = {
      description = "Download ${llm.hfFile}";
      wants = [ "network-online.target" ];
      after = [ "network-online.target" ];
      unitConfig.ConditionPathExists = "!${modelPath}";
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = lib.escapeShellArgs [
          (lib.getExe' pkgs.python3Packages.huggingface-hub "hf")
          "download" llm.hfRepo llm.hfFile "--local-dir" llm.modelDir
        ];
        TimeoutStartSec = "6h";
      };
    };

    systemd.services.llama-server = {
      description = "llama-server (5070 + 4x1070 over RPC)";
      wantedBy = [ "multi-user.target" ];
      wants = [ "network-online.target" "llama-model-fetch.service" ];
      requires = [ "microvm@pascal.service" ];
      partOf = [ "microvm@pascal.service" ]; # restart when the VM restarts
      after = [
        "network-online.target"
        "llama-model-fetch.service"
        "microvm@pascal.service"
        "nvidia-persistenced.service"
      ];
      unitConfig.ConditionPathExists = modelPath;
      serviceConfig = {
        ExecStartPre = waitForRpc;
        ExecStart = "${cfg.package}/bin/llama-server ${lib.escapeShellArgs args}";
        Restart = "on-failure";
        RestartSec = 15;
        DynamicUser = true;
        SupplementaryGroups = [ "video" "render" ];
        TimeoutStartSec = "10min"; # pushing ~20 GB to the VM takes a while
      };
    };
  };
}
