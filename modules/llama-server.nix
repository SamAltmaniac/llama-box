# llama-server on the host: local RTX 5070 (CUDA0) + the four 1070s in the
# Pascal microVM over RPC (RPC0..RPC3 — llama.cpp puts RPC devices first).
{ config, lib, pkgs, settings, ... }:
let
  cfg = config.services.llama-box;
  llm = settings.llm;
  p = settings.pascal;
  keyFile = settings.remote.apiKeyFile;
  m = llm.models.${llm.model} or (throw
    "settings.llm.model = \"${llm.model}\" is not in settings.llm.models (${lib.concatStringsSep ", " (builtins.attrNames llm.models)})");
  modelDir = "${llm.modelDir}/${llm.model}";
  modelPath = "${modelDir}/${m.file}";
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
    "--ctx-size" (toString m.context)
    "--parallel" "1"
    "--jinja"
    "--metrics" # Prometheus endpoint at /metrics (needs an API key when one is set)
  ]
  ++ lib.optionals (llm.tensorSplit != null) [ "--tensor-split" llm.tensorSplit ]
  ++ m.args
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

    # Downloads the active model once (into modelDir/<name>/); skipped if the
    # file is already there. Starts llama-server when the download finishes.
    systemd.services.llama-model-fetch = {
      description = "Download model ${llm.model} (${m.repo})";
      wants = [ "network-online.target" ];
      after = [ "network-online.target" ];
      unitConfig = {
        ConditionPathExists = "!${modelPath}";
        RequiresMountsFor = llm.modelDir; # wait for the model array, if any
      };
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = lib.escapeShellArgs ([
          (lib.getExe' pkgs.python3Packages.huggingface-hub "hf")
          "download" m.repo "--local-dir" modelDir
        ] ++ lib.concatMap (pat: [ "--include" pat ]) m.include);
        ExecStartPost = "${pkgs.systemd}/bin/systemctl --no-block start llama-server.service";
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
      description = "llama-server: ${llm.model} (5070 + 4x1070 over RPC)";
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
      unitConfig = {
        ConditionPathExists = modelPath;
        RequiresMountsFor = llm.modelDir;
      };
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
