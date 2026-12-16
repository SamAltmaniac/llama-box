# Keyboard & Mouse Games for a young child, next to the tutor (modules/tutor).
# Nine short games for the skills everything else on her laptop relies on:
#   trackpad  Bubbles (move the pointer), Balloons (click), Feed the animals
#             (drag), Under the sea (two-finger scroll)
#   keyboard  Find the letter, Letter bubbles, Big keys (space, return,
#             delete), Puppy walk (arrow keys), Type a word
# Each has 3-4 levels; a tidy round moves her up one. The code decides and
# checks everything (web/app.js); no language model is involved. Sentences
# are spoken by the tutor's Kokoro voice through games-server.py, which
# caches each one, and keeps her progress in /var/lib/kid-games.
#
# Published tailnet-only at https://<host>.<tailnet>.ts.net:<tutor port>/games/
# by modules/remote-access.nix. Settings: settings.kidGames.
{ config, lib, pkgs, options, settings, ... }:
let
  t = settings.tutor or { enable = false; };
  kg = settings.kidGames or { enable = false; };
  cfg = config.services.kid-games;
  stateDir = "/var/lib/kid-games";

  appConfig = pkgs.writeText "kid-games.json" (builtins.toJSON {
    tutorUrl = "/"; # the tutor is on the same address
    tutorModel = "tutor"; # modules/tutor's preset
    naturalScrolling = kg.naturalScrolling or false;
    words = kg.words or [ ];
    roundLength = kg.roundLength or { };
  });

  server = ./games-server.py;

  # `kid-games`: her levels, stars, days played and tricky keys.
  report = pkgs.writeShellScriptBin "kid-games" ''
    if [ "$(id -u)" != 0 ]; then exec sudo "$0" "$@"; fi
    STATE_DIR=${stateDir} exec ${pkgs.python3}/bin/python3 -I ${server} --report
  '';
in
{
  options.services.kid-games.port = lib.mkOption {
    type = lib.types.port;
    default = 8121;
    description = "Local port of the games server (127.0.0.1 only).";
  };

  config = lib.mkIf (t.enable && kg.enable) (lib.mkMerge [
    {
      systemd.services.kid-games = {
        description = "Keyboard & Mouse Games for the tutor's user";
        wantedBy = [ "multi-user.target" ];
        wants = [ "kokoro-tts.service" ];
        after = [ "network.target" "kokoro-tts.service" ];
        environment = {
          GAMES_HOST = "127.0.0.1";
          GAMES_PORT = toString cfg.port;
          WEB_DIR = "${./web}";
          CONFIG_FILE = "${appConfig}";
          STATE_DIR = stateDir;
          CACHE_DIR = "/var/cache/kid-games"; # speech: not worth backing up
          KOKORO_URL = "http://127.0.0.1:8880/v1/audio/speech"; # modules/tutor
          KOKORO_VOICE = t.voice;
          KOKORO_SPEED = toString t.speed;
        };
        serviceConfig = {
          ExecStart = "${pkgs.python3}/bin/python3 -I ${server}";
          DynamicUser = true;
          StateDirectory = "kid-games";
          CacheDirectory = "kid-games";
          Restart = "on-failure";
          RestartSec = 5;
          PrivateTmp = true;
          ProtectHome = true;
          ProtectSystem = "strict";
          NoNewPrivileges = true;
          RestrictAddressFamilies = [ "AF_INET" "AF_INET6" ];
        };
      };
      environment.systemPackages = [ report ];
    }

    # Her progress goes in the weekly note (modules/learning-note) and the
    # backups (modules/kid-backup), when those modules are present.
    (lib.optionalAttrs (options.services ? learning-note) {
      services.learning-note.feeds.kid-games = {
        title = "Keyboard & Mouse Games";
        path = "${stateDir}/progress.jsonl";
      };
    })
    (lib.optionalAttrs (options.services ? kid-backup) {
      # DynamicUser keeps the real files under /var/lib/private.
      services.kid-backup.paths = [ "/var/lib/private/kid-games" ];
      services.kid-backup.named.kid-games = [ "/var/lib/private/kid-games" ];
    })
  ]);
}
