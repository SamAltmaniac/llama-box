# llama-server across both GPUs: RTX 5070 + RTX 5060 Ti, layer split.
# CUDA device names follow PCI bus order (CUDA_DEVICE_ORDER=PCI_BUS_ID), the
# same as nvidia-smi's index; settings.llm.devices picks the order they're used.
{ config, lib, pkgs, settings, ... }:
let
  cfg = config.services.llama-box;
  llm = settings.llm;
  engine = import ./engine.nix { inherit lib settings; };
  keyFile = settings.remote.apiKeyFile;
  m = llm.models.${llm.model} or (throw
    "settings.llm.model = \"${llm.model}\" is not in settings.llm.models (${lib.concatStringsSep ", " (builtins.attrNames llm.models)})");
  modelDir = "${llm.modelDir}/${llm.model}";
  modelPath = "${modelDir}/${m.file}";

  args = [
    "--model" modelPath
    "--host" "0.0.0.0"
    "--port" (toString llm.port)
    # Model id in /v1/models = the profile name (e.g. "qwen4-35b"), not the
    # file path; the tutor preset in Open WebUI is built on this id.
    "--alias" llm.model
    # No --n-gpu-layers: --fit places layers by free VRAM per card and, if the
    # model is too big, keeps some MoE experts in RAM. It only adjusts what is
    # left unset (a manual tensorSplit or --override-tensor turns it off).
    "--fit" "on"
    "--split-mode" "layer"
    "--flash-attn" "on"
    "--cache-type-k" "q8_0"
    "--cache-type-v" "q8_0"
    "--ctx-size" (toString m.context)
    "--parallel" "1"
    "--jinja"
    "--metrics" # Prometheus endpoint at /metrics (needs an API key when one is set)
  ]
  # Optional extra files from the same download folder.
  ++ lib.optionals (m ? draft) [ "--model-draft" "${modelDir}/${m.draft}" ]
  ++ lib.optionals (m ? mmproj) [ "--mmproj" "${modelDir}/${m.mmproj}" ]
  ++ lib.optionals (llm.devices != null) [ "--device" (lib.concatStringsSep "," llm.devices) ]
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
    # The first key alone, for Prometheus to scrape Basalt, which takes only that one.
    ( umask 077; grep -v '^[[:space:]]*#' ${keyFile} | grep -m1 . | tr -d '\n' > ${dirOf keyFile}/first-key )
    chmod 600 ${keyFile} "$metrics"
  '';
in
{
  options.services.llama-box.package = lib.mkOption {
    type = lib.types.package;
    # CUDA build (default cudaPackages, sm_120 via nixpkgs.config).
    default = pkgs.llamaPackages.llama-cpp.override {
      useCuda = true;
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
      description = "llama-server: ${llm.model} (5070 + 5060 Ti)";
      # Not at boot while Basalt is the default engine (settings.basalt.autostart).
      wantedBy = lib.optional (!engine.isBasalt) "multi-user.target";
      wants = [ "network-online.target" "llama-model-fetch.service" ];
      requires = lib.optional (keyFile != null) "llama-api-key-init.service";
      after = [
        "network-online.target"
        "llama-model-fetch.service"
        "nvidia-persistenced.service"
      ] ++ lib.optional (keyFile != null) "llama-api-key-init.service";
      unitConfig = {
        ConditionPathExists = modelPath;
        RequiresMountsFor = llm.modelDir;
      };
      # CUDA's default order is "fastest first", which needn't match nvidia-smi.
      environment.CUDA_DEVICE_ORDER = "PCI_BUS_ID";
      serviceConfig = {
        ExecStart = "${cfg.package}/bin/llama-server ${lib.escapeShellArgs args}"
          # The key reaches the sandboxed (DynamicUser) service as a systemd credential.
          + lib.optionalString (keyFile != null) " --api-key-file %d/api-keys";
        LoadCredential = lib.optional (keyFile != null) "api-keys:${keyFile}";
        Restart = "on-failure";
        RestartSec = 15;
        DynamicUser = true;
        SupplementaryGroups = [ "video" "render" ];
        TimeoutStartSec = "10min"; # reading tens of GB from SATA and filling both cards
      };
    };
  };
}
