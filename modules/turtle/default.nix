# Turtle Code: a picture-block coding game for a young child, next to the
# tutor (modules/tutor). She steers a turtle through garden mazes, then
# draws shapes with it, using arrow, turn, repeat and pen blocks she taps or
# drags; no reading or typing needed. Five worlds of levels (39 in all) and
# a Free Draw page with her saved pictures. The 📜 button in Free Draw shows
# the same program as real Logo, for later.
#
# Code decides everything with a right answer (web/game.js): what each block
# does, whether a level is solved, and every hint. The language model is not
# involved. Sentences are spoken by the tutor's Kokoro voice through
# turtle-server.py, which caches each one on disk. Every level is checked at
# build time by test_turtle.js (each level solvable within its block limit,
# and following the hints from an empty program solves it).
#
# Published tailnet-only at https://<host>.<tailnet>.ts.net:<tutor port>/turtle/
# by modules/remote-access.nix. Settings: settings.turtle.
{ config, options, lib, pkgs, settings, ... }:
let
  t = settings.tutor or { enable = false; };
  tc = settings.turtle or { enable = false; };
  cfg = config.services.turtle-code;

  # The game's files, after every level has passed the checks.
  web = pkgs.runCommand "turtle-code-web" { nativeBuildInputs = [ pkgs.nodejs ]; } ''
    node ${./test_turtle.js} ${./web}
    cp -r ${./web} $out
  '';

  appConfig = pkgs.writeText "turtle-code.json" (builtins.toJSON {
    logoWords = tc.logoWords or true;
    unlockAll = tc.unlockAll or false;
    maxRepeat = tc.maxRepeat or 12;
  });
in
{
  options.services.turtle-code.port = lib.mkOption {
    type = lib.types.port;
    default = 8131;
    description = "Local port of the Turtle Code server (127.0.0.1 only).";
  };

  config = lib.mkIf (t.enable && tc.enable) (lib.mkMerge [
  # Her levels and saved pictures go in the kid backups (modules/kid-backup),
  # when that module is on this host. The speech cache can be made again.
  (lib.optionalAttrs (options.services ? kid-backup) {
    services.kid-backup.paths = [ "/var/lib/turtle-code/progress.json" ];
    services.kid-backup.named.turtle = [ "/var/lib/turtle-code/progress.json" ];
  })
  # Each level she tries goes in the weekly note (modules/learning-note),
  # when that module is on this host.
  (lib.optionalAttrs (options.services ? learning-note) {
    services.learning-note.feeds.turtle = {
      title = "Turtle Code";
      path = "/var/lib/turtle-code/activity.jsonl";
    };
  })
  {
    assertions = [{
      assertion = (tc.maxRepeat or 12) >= 8 && (tc.maxRepeat or 12) <= 36;
      message = "settings.turtle.maxRepeat must be between 8 (the levels need it) and 36.";
    }];

    systemd.services.turtle-code = {
      description = "Turtle Code, a picture-block coding game for the tutor";
      wantedBy = [ "multi-user.target" ];
      wants = [ "kokoro-tts.service" ];
      after = [ "network.target" "kokoro-tts.service" ];
      environment = {
        TURTLE_HOST = "127.0.0.1";
        TURTLE_PORT = toString cfg.port;
        WEB_DIR = "${web}";
        CONFIG_FILE = "${appConfig}";
        PROGRESS_FILE = "/var/lib/turtle-code/progress.json";
        ACTIVITY_FILE = "/var/lib/turtle-code/activity.jsonl";
        CACHE_DIR = "/var/lib/turtle-code/speech";
        KOKORO_URL = "http://127.0.0.1:8880/v1/audio/speech"; # modules/tutor
        KOKORO_VOICE = t.voice;
        KOKORO_SPEED = toString t.speed;
      };
      serviceConfig = {
        ExecStart = "${pkgs.python3}/bin/python3 ${./turtle-server.py}";
        DynamicUser = true;
        StateDirectory = "turtle-code";
        Restart = "on-failure";
        RestartSec = 5;
        PrivateTmp = true;
        ProtectHome = true;
        ProtectSystem = "strict";
        NoNewPrivileges = true;
        RestrictAddressFamilies = [ "AF_INET" "AF_INET6" ];
      };
    };
  }
  ]);
}
