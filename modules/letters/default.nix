# Letters & Sounds for a child starting to read (README, "Letters & Sounds"):
#   ✏️ Write   trace each letter with the tablet pen (or mouse) while
#              hearing its sound; the code checks where she starts, which
#              way she goes and that she gets all the way round
#   👂 Sounds  hear a sound and find its letter; picture first sounds
#   🧩 Build   make words from letter tiles (s-a-t, sat!)
#   📖 Read    sound out a word and find its picture; spot tricky words
#
# Like Clock & Calendar, code and fixed word lists decide every answer
# (web/data.js, web/trace.js); no language model is involved. Sentences are
# spoken by the tutor's Kokoro voice; each letter sound is cut out of a
# slowly said word by Kokoro's /v1/audio/sound (modules/tutor), or is a
# grown-up's recording made on the app's grown-ups page.
#
# Published tailnet-only at https://<host>.<tailnet>.ts.net:<tutor port>/letters/
# by its own small unit below, which re-runs whenever the main Tailscale
# setup (modules/remote-access.nix) does. Settings: settings.letters
# (optional; on whenever the tutor is).
{ config, lib, pkgs, options, settings, ... }:
let
  t = settings.tutor or { enable = false; };
  lt = { enable = true; startSet = 1; } // (settings.letters or { });
  cfg = config.services.letters;
  stateDir = "/var/lib/letters";
  ts = "${config.services.tailscale.package}/bin/tailscale";

  appConfig = pkgs.writeText "letters.json" (builtins.toJSON {
    startSet = lt.startSet;
  });
in
{
  options.services.letters.port = lib.mkOption {
    type = lib.types.port;
    default = 8096;
    description = "Local port of the Letters & Sounds server (127.0.0.1 only).";
  };

  config = lib.mkIf (t.enable && lt.enable) (lib.mkMerge [
    {
      assertions = [{
        assertion = builtins.isInt lt.startSet && lt.startSet >= 1 && lt.startSet <= 10;
        message = "settings.letters.startSet is a set number from 1 to 10 (see modules/letters/web/data.js).";
      }];

      systemd.services.letters = {
        description = "Letters & Sounds for the tutor";
        wantedBy = [ "multi-user.target" ];
        wants = [ "kokoro-tts.service" ];
        after = [ "network.target" "kokoro-tts.service" ];
        environment = {
          LETTERS_HOST = "127.0.0.1";
          LETTERS_PORT = toString cfg.port;
          WEB_DIR = "${./web}";
          CONFIG_FILE = "${appConfig}";
          STATE_DIR = stateDir; # her progress, grown-ups' recordings
          CACHE_DIR = "/var/cache/letters"; # spoken sentences and sounds
          KOKORO_URL = "http://127.0.0.1:8880/v1/audio/speech"; # modules/tutor
          KOKORO_VOICE = t.voice;
          KOKORO_SPEED = toString t.speed;
        };
        serviceConfig = {
          ExecStart = "${pkgs.python3}/bin/python3 ${./letters-server.py}";
          DynamicUser = true;
          StateDirectory = "letters";
          CacheDirectory = "letters";
          Restart = "on-failure";
          RestartSec = 5;
          PrivateTmp = true;
          ProtectHome = true;
          ProtectSystem = "strict";
          NoNewPrivileges = true;
          RestrictAddressFamilies = [ "AF_INET" "AF_INET6" ];
        };
      };

      # <tutor address>/letters/ on the tailnet. The main setup starts with
      # `tailscale serve reset`, so this runs after it, and again whenever
      # it re-runs (PartOf + WantedBy).
      systemd.services.letters-tailscale = {
        description = "Publish Letters & Sounds on the tutor's Tailscale address";
        wantedBy = [ "llama-tailscale-expose.service" ];
        partOf = [ "llama-tailscale-expose.service" ];
        after = [ "llama-tailscale-expose.service" ];
        serviceConfig = {
          Type = "oneshot";
          RemainAfterExit = true;
        };
        script = ''
          echo "Publishing Letters & Sounds at :${toString t.httpsPort}/letters (tailnet)"
          timeout 60 ${ts} serve --bg --yes --https=${toString t.httpsPort} \
            --set-path /letters http://127.0.0.1:${toString cfg.port} </dev/null
        '';
      };
    }

    # Her progress and any recorded sounds go in the kid backup, where that
    # module exists (modules/kid-backup).
    (lib.optionalAttrs (options.services ? kid-backup) {
      services.kid-backup.paths = [ stateDir ];
    })
  ]);
}
