# Basalt: a second engine beside llama-server (settings.basalt, README "Basalt").
#
# One Basalt server holds several models behind its router: a request's
# `model` field picks one, and the server swaps engines on the fly (one
# loaded at a time; clients wait through a swap). The stats page's model
# menu (http://llama:<port>/) loads and unloads them by hand.
#
# Basalt and llama-server share the GPUs, so they never run together: the
# units conflict, and starting one stops the other.
#   sudo systemctl start basalt          # stops llama-server
#   sudo systemctl start llama-server    # stops basalt
#
# Speech (settings.basalt.speech): the chat drawer of the page gets a talk
# button and "Read aloud" (speech.js, added to the page at build time), served
# by basalt-speech (speech-server.py: Whisper here, Kokoro from the tutor).
# modules/remote-access.nix publishes the page and /speech together on a
# tailnet-only HTTPS port, since browsers only allow the microphone over HTTPS.
#
# basalt-fetch downloads each pack in settings.basalt.models that isn't on
# disk yet into <llm.modelDir>/basalt/, one after another. The server only
# lists the packs that are already there, so it can start while the rest
# download (restart it to pick up new ones).
{ config, lib, pkgs, settings, ... }:
let
  b = settings.basalt or { enable = false; };
  llm = settings.llm;
  keyFile = settings.remote.apiKeyFile;

  sp = b.speech or { enable = false; };
  speechOn = b.enable && (sp.enable or false);
  speechPort = 8882;
  tutorOn = (settings.tutor or { enable = false; }).enable;

  # With speech on, the page loads speech.js after its own scripts.
  basalt =
    let upstream = pkgs.callPackage ./package.nix { };
    in if !speechOn then upstream else upstream.overrideAttrs (old: {
      postPatch = (old.postPatch or "") + ''
        substitute ${./speech.js} serve/web/speech.js \
          --replace-fail '@httpsPort@' ${toString sp.httpsPort}
        substituteInPlace serve/web/index.html --replace-fail \
          '<script defer src="web/shell.js"></script>' \
          '<script defer src="web/shell.js"></script><script defer src="web/speech.js"></script>'
      '';
    });

  speechPython = pkgs.python3.withPackages (ps: [ ps.faster-whisper ]);

  packDir = "${llm.modelDir}/basalt";
  packPath = m: "${packDir}/${m.file}";

  # Basalt config, version 2 (docs/configuration/models.md in the Basalt
  # repo), with every configured pack. The start script drops the ones not
  # downloaded yet. Paths are absolute, so where the file lives doesn't matter.
  fullConfig = pkgs.writeText "basalt_config.json" (builtins.toJSON {
    version = 2;
    models = map (m: { model = packPath m; alias = m.alias; } // m.settings) b.models;
    engine = b.engineSettings;
    server = { host = "0.0.0.0"; port = b.port; } // b.serverSettings;
  });

  jq = lib.getExe pkgs.jq;

  # The server writes a totals file beside its config, so it runs from a
  # copy in the state directory. The API key: Basalt reads the FIRST line of
  # --api-key-file, while llama-server's key file starts with a comment, so
  # the first key line is copied out.
  start = pkgs.writeShellScript "basalt-start" ''
    set -eu
    cfg="$STATE_DIRECTORY/basalt_config.json"
    # Keep only the packs that are on disk.
    present=()
    while IFS= read -r f; do
      [ -f "$f" ] && present+=("$f")
    done < <(${jq} -r '.models[].model' ${fullConfig})
    if [ ''${#present[@]} -eq 0 ]; then
      echo "basalt: no pack downloaded yet in ${packDir} (see: journalctl -u basalt-fetch)" >&2
      exit 1
    fi
    ${jq} --args '.models |= map(select(.model as $m | $ARGS.positional | index($m)))' \
      "''${present[@]}" < ${fullConfig} > "$cfg"
    chmod 600 "$cfg"
    echo "basalt: serving $(${jq} -r '[.models[].alias] | join(", ")' "$cfg")"
    args=(serve --config "$cfg" --host 0.0.0.0)
    ${lib.optionalString (keyFile != null) ''
      grep -v '^[[:space:]]*#' "$CREDENTIALS_DIRECTORY/api-keys" | grep -m1 . > "$RUNTIME_DIRECTORY/api-key"
      args+=(--api-key-file "$RUNTIME_DIRECTORY/api-key")
    ''}
    exec ${basalt}/bin/basalt "''${args[@]}"
  '';

  # Downloads the missing packs one by one. hf prints no progress under
  # systemd, so a line per pack says what it is fetching.
  fetch = pkgs.writeShellScript "basalt-fetch" (''
    set -u
    rc=0
  '' + lib.concatMapStrings (m: ''
    if [ -f ${lib.escapeShellArg (packPath m)} ]; then
      echo "have ${m.alias} (${m.file})"
    else
      echo "fetching ${m.alias}: ${m.repo} ${m.file} (watch: ls -l ${packDir}/.cache/huggingface/download/)"
      ${basalt.python}/bin/hf download ${lib.escapeShellArgs [ m.repo m.file "--local-dir" packDir ]} \
        && echo "done ${m.alias}" || { echo "FAILED ${m.alias}"; rc=1; }
    fi
  '') b.models + ''
    exit $rc
  '');
in
lib.mkIf b.enable {
  assertions = [{
    assertion = !speechOn || !(builtins.elem sp.httpsPort [ 443 8443 10000 ]);
    message = "settings.basalt.speech.httpsPort must not be 443, 8443 or 10000: those are the ports Tailscale Funnel can make public.";
  }];
  warnings = lib.optional (speechOn && !tutorOn)
    "settings.basalt.speech: \"Read aloud\" uses the tutor's Kokoro voice, which only runs with settings.tutor.enable; the talk button works without it.";

  environment.systemPackages = [ basalt ];

  systemd.tmpfiles.rules = [ "d ${packDir} 0755 root root -" ];

  networking.firewall.allowedTCPPorts = [ b.port ];

  systemd.services.basalt-fetch = {
    description = "Download Basalt packs into ${packDir}";
    wantedBy = [ "multi-user.target" ];
    wants = [ "network-online.target" ];
    after = [ "network-online.target" ];
    unitConfig.RequiresMountsFor = llm.modelDir;
    # Re-run on every rebuild that changes the list of packs (hf resumes a
    # partial download). "simple", not "oneshot", so a rebuild doesn't sit
    # waiting for 150 GB to arrive.
    restartTriggers = [ fullConfig ];
    serviceConfig = {
      Type = "simple";
      RemainAfterExit = true;
      ExecStart = fetch;
      TimeoutStartSec = "infinity"; # 150+ GB on a home connection
    };
  };

  systemd.services.basalt = {
    description = "Basalt: ${lib.concatMapStringsSep ", " (m: m.alias) b.models}";
    wantedBy = lib.optional b.autostart "multi-user.target";
    conflicts = [ "llama-server.service" ];
    wants = [ "network-online.target" ];
    after = [
      "network-online.target"
      "nvidia-persistenced.service"
      "llama-server.service" # stop it (and free its VRAM) before starting
    ] ++ lib.optional (keyFile != null) "llama-api-key-init.service";
    requires = lib.optional (keyFile != null) "llama-api-key-init.service";
    unitConfig.RequiresMountsFor = llm.modelDir;
    # GPU numbers are nvidia-smi's, as in settings.llm.devices.
    environment.CUDA_DEVICE_ORDER = "PCI_BUS_ID";
    serviceConfig = {
      ExecStart = start;
      LoadCredential = lib.optional (keyFile != null) "api-keys:${keyFile}";
      DynamicUser = true;
      StateDirectory = "basalt"; # config copy, totals, ~/.cache/basalt (engine logs)
      RuntimeDirectory = "basalt";
      Environment = [ "HOME=/var/lib/basalt" ];
      SupplementaryGroups = [ "video" "render" ];
      LimitMEMLOCK = "infinity"; # pinned host buffers for spilled experts
      Restart = "on-failure";
      RestartSec = 15;
      TimeoutStartSec = "10min";
    };
  };

  # Whisper in, Kokoro out, for the page's chat drawer. Runs whether or not
  # Basalt does (it is all CPU), so the page works the moment Basalt is up.
  systemd.services.basalt-speech = lib.mkIf speechOn {
    description = "Speech for Basalt's chat (Whisper ${sp.whisperModel}, Kokoro)";
    wantedBy = [ "multi-user.target" ];
    wants = [ "network-online.target" ] ++ lib.optional tutorOn "kokoro-tts.service";
    after = [ "network-online.target" ]
      ++ lib.optional (keyFile != null) "llama-api-key-init.service";
    requires = lib.optional (keyFile != null) "llama-api-key-init.service";
    environment = {
      SPEECH_HOST = "127.0.0.1";
      SPEECH_PORT = toString speechPort;
      KOKORO_URL = "http://127.0.0.1:8880"; # modules/tutor
      SPEECH_VOICE = sp.voice;
      SPEECH_SPEED = toString sp.speed;
      WHISPER_MODEL = sp.whisperModel;
      WHISPER_THREADS = "4";
      HF_HOME = "/var/lib/basalt-speech/hf"; # the Whisper model, fetched on first use
      HOME = "/var/lib/basalt-speech";
    };
    serviceConfig = {
      ExecStart = "${speechPython}/bin/python ${./speech-server.py}";
      LoadCredential = lib.optional (keyFile != null) "api-keys:${keyFile}";
      DynamicUser = true;
      StateDirectory = "basalt-speech";
      WorkingDirectory = "/var/lib/basalt-speech";
      Restart = "on-failure";
      RestartSec = 15;
      CPUWeight = 50; # Basalt's RAM experts come first
      Nice = 5;
      PrivateTmp = true;
      ProtectHome = true;
      NoNewPrivileges = true;
    };
  };
}
