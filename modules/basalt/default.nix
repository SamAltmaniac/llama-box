# Basalt: a second engine beside llama-server, for trying Qwen4-35B-A3B in
# Basalt's NVFP4 pack (settings.basalt, README "Basalt").
#
# The two engines share the GPUs, so they never run together: the units
# conflict, and starting one stops the other.
#   sudo systemctl start basalt          # stops llama-server
#   sudo systemctl start llama-server    # stops basalt
#
# basalt-fetch downloads the pack (34.4 GB) into <llm.modelDir>/basalt/ once.
# The pack's n-gram table is read from there while it runs (ple-io "direct",
# 4 KiB reads), so it belongs on the striped SSD array.
{ config, lib, pkgs, settings, ... }:
let
  b = settings.basalt or { enable = false; };
  llm = settings.llm;
  keyFile = settings.remote.apiKeyFile;

  basalt = pkgs.callPackage ./package.nix { };

  packDir = "${llm.modelDir}/basalt";
  packPath = "${packDir}/${b.pack.file}";

  # Basalt config, version 2 (docs/configuration in the Basalt repo). Paths in
  # it are absolute, so where the file lives doesn't matter.
  configFile = pkgs.writeText "basalt_config.json" (builtins.toJSON {
    version = 2;
    models = [
      ({
        model = packPath;
        alias = b.alias;
        gpu = b.gpu;
        max-context = b.maxContext;
        kv = b.kv;
        ple-io = b.pleIo;
      }
      // lib.optionalAttrs (b.gpuMode != null) { gpu-mode = b.gpuMode; }
      // b.extraModelSettings)
    ];
    engine = b.engineSettings;
    server = { host = "0.0.0.0"; port = b.port; };
  });

  # The server writes a totals file beside its config, so it runs from a
  # copy in the state directory. The API key: Basalt reads the FIRST line of
  # --api-key-file, while llama-server's key file starts with a comment, so
  # the first key line is copied out.
  start = pkgs.writeShellScript "basalt-start" ''
    set -eu
    install -m 600 ${configFile} "$STATE_DIRECTORY/basalt_config.json"
    args=(serve --config "$STATE_DIRECTORY/basalt_config.json" --host 0.0.0.0)
    ${lib.optionalString (keyFile != null) ''
      grep -v '^[[:space:]]*#' "$CREDENTIALS_DIRECTORY/api-keys" | grep -m1 . > "$RUNTIME_DIRECTORY/api-key"
      args+=(--api-key-file "$RUNTIME_DIRECTORY/api-key")
    ''}
    exec ${basalt}/bin/basalt "''${args[@]}"
  '';
in
lib.mkIf b.enable {
  environment.systemPackages = [ basalt ];

  systemd.tmpfiles.rules = [ "d ${packDir} 0755 root root -" ];

  networking.firewall.allowedTCPPorts = [ b.port ];

  systemd.services.basalt-fetch = {
    description = "Download Basalt pack ${b.pack.file} (${b.pack.repo})";
    wantedBy = [ "multi-user.target" ];
    wants = [ "network-online.target" ];
    after = [ "network-online.target" ];
    unitConfig = {
      ConditionPathExists = "!${packPath}";
      RequiresMountsFor = llm.modelDir;
    };
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = lib.escapeShellArgs [
        "${basalt.python}/bin/hf" "download" b.pack.repo b.pack.file "--local-dir" packDir
      ];
      TimeoutStartSec = "6h";
    };
  };

  systemd.services.basalt = {
    description = "Basalt: ${b.alias} (${b.pack.file})";
    wantedBy = lib.optional b.autostart "multi-user.target";
    conflicts = [ "llama-server.service" ];
    wants = [ "network-online.target" ];
    after = [
      "network-online.target"
      "basalt-fetch.service"
      "nvidia-persistenced.service"
      "llama-server.service" # stop it (and free its VRAM) before starting
    ] ++ lib.optional (keyFile != null) "llama-api-key-init.service";
    requires = lib.optional (keyFile != null) "llama-api-key-init.service";
    unitConfig = {
      ConditionPathExists = packPath;
      RequiresMountsFor = llm.modelDir;
    };
    # GPU numbers are nvidia-smi's, as in settings.llm.devices.
    environment.CUDA_DEVICE_ORDER = "PCI_BUS_ID";
    serviceConfig = {
      ExecStart = start;
      LoadCredential = lib.optional (keyFile != null) "api-keys:${keyFile}";
      DynamicUser = true;
      StateDirectory = "basalt"; # config copy, totals, ~/.cache/basalt (engine log)
      RuntimeDirectory = "basalt";
      Environment = [ "HOME=/var/lib/basalt" ];
      SupplementaryGroups = [ "video" "render" ];
      LimitMEMLOCK = "infinity"; # pinned host buffers for spilled experts
      Restart = "on-failure";
      RestartSec = 15;
      TimeoutStartSec = "10min";
    };
  };
}
