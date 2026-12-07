# llama-server on the host: local RTX 5070 (CUDA0) + the four 1070s in the
# Pascal microVM over RPC (RPC0..RPC3 — llama.cpp puts RPC devices first).
{ config, lib, pkgs, settings, ... }:
let
  cfg = config.services.llama-box;
  llm = settings.llm;
  p = settings.pascal;
  keyFile = settings.remote.apiKeyFile;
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
    "--metrics" # Prometheus endpoint at /metrics (needs an API key when one is set)
  ]
  ++ lib.optionals llm.ngramTableOnGpu [
    # n-gram hash-embedding table; llama.cpp keeps it on CPU by default.
    "--override-tensor" "per_layer_token_embd=CUDA0"
  ]
  ++ lib.optionals (llm.tensorSplit != null) [ "--tensor-split" llm.tensorSplit ]
  ++ llm.extraArgs;

  # Creates the API key file on first boot if it doesn't exist (never in the repo).
  initApiKey = pkgs.writeShellScript "llama-api-key-init" ''
    set -eu
    if [ ! -s ${keyFile} ]; then
      umask 077
      mkdir -p "$(dirname ${keyFile})"
      echo "# llama-server API keys, one per line. Generated $(date -Is)." > ${keyFile}
      ${pkgs.openssl}/bin/openssl rand -hex 32 >> ${keyFile}
      echo "Generated a new llama-server API key in ${keyFile}"
    fi
    # Separate key for Prometheus to scrape /metrics; also accepted by the server.
    metrics=${dirOf keyFile}/metrics-key
    if [ ! -s "$metrics" ]; then
      umask 077
      ${pkgs.openssl}/bin/openssl rand -hex 32 | tr -d '\n' > "$metrics"
    fi
    if ! grep -qxF "$(cat "$metrics")" ${keyFile}; then
      { echo "# prometheus scrape key (metrics-key)"; cat "$metrics"; echo; } >> ${keyFile}
    fi
    chmod 600 ${keyFile} "$metrics"
  '';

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

    systemd.services.llama-api-key-init = lib.mkIf (keyFile != null) {
      description = "Create the llama-server API key if missing";
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = initApiKey;
      };
    };

    systemd.services.llama-server = {
      description = "llama-server (5070 + 4x1070 over RPC)";
      wantedBy = [ "multi-user.target" ];
      wants = [ "network-online.target" "llama-model-fetch.service" ];
      requires = [ "microvm@pascal.service" ]
        ++ lib.optional (keyFile != null) "llama-api-key-init.service";
      partOf = [ "microvm@pascal.service" ]; # restart when the VM restarts
      after = [
        "network-online.target"
        "llama-model-fetch.service"
        "microvm@pascal.service"
        "nvidia-persistenced.service"
      ] ++ lib.optional (keyFile != null) "llama-api-key-init.service";
      unitConfig.ConditionPathExists = modelPath;
      serviceConfig = {
        ExecStartPre = waitForRpc;
        ExecStart = "${cfg.package}/bin/llama-server ${lib.escapeShellArgs args}"
          # The key reaches the sandboxed (DynamicUser) service as a systemd credential.
          + lib.optionalString (keyFile != null) " --api-key-file %d/api-keys";
        LoadCredential = lib.optional (keyFile != null) "api-keys:${keyFile}";
        Restart = "on-failure";
        RestartSec = 15;
        DynamicUser = true;
        SupplementaryGroups = [ "video" "render" ];
        TimeoutStartSec = "10min"; # pushing the 1070s' weights to the VM takes a while
      };
    };
  };
}
