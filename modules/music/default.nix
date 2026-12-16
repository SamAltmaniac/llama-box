# Music Time for a young child, next to the tutor (modules/tutor):
#   - a piano with eight rainbow keys (and black keys) played from the
#     laptop's home row or by tapping; piano, xylophone, bells and robot
#     sounds; record a tune and play it back
#   - Copy me: hear a short tune, play it back (three levels)
#   - Drum beat: keep a steady beat, then copy drum patterns (ta, ta-a,
#     ti-ti, shh)
#   - Up or down: hear two notes, say whether the music went up or down
#   - Songs: follow the shining key through eight public-domain songs
#
# All sound is synthesised in her browser with Web Audio, so a key sounds
# the moment she presses it, and code makes and checks every tune and
# rhythm (web/app.js); no language model is involved. Spoken instructions
# use the tutor's Kokoro voice through the Clock & Calendar server program
# (../clock-calendar/clock-server.py), run here as a separate service with
# its own speech cache.
#
# Published tailnet-only at https://<host>.<tailnet>.ts.net:<tutor port>/music/
# by modules/remote-access.nix. Settings: settings.music.
{ config, lib, pkgs, settings, ... }:
let
  t = settings.tutor or { enable = false; };
  m = settings.music or { enable = false; };
  cfg = config.services.music-time;
  stateDir = "/var/lib/music-time";

  appConfig = pkgs.writeText "music-time.json" (builtins.toJSON {
    noteNames = m.noteNames or "none";
    blackKeys = m.blackKeys or true;
    volume = m.volume or 0.8;
  });
in
{
  options.services.music-time.port = lib.mkOption {
    type = lib.types.port;
    default = 8098;
    description = "Local port of the Music Time server (127.0.0.1 only).";
  };

  config = lib.mkIf (t.enable && m.enable) {
    assertions = [{
      assertion = builtins.elem (m.noteNames or "none") [ "none" "letters" "solfege" ]
        && (m.volume or 0.8) > 0 && (m.volume or 0.8) <= 1;
      message = "settings.music: noteNames is \"none\", \"letters\" or \"solfege\"; volume is above 0 and at most 1.";
    }];

    systemd.services.music-time = {
      description = "Music Time games for the tutor";
      wantedBy = [ "multi-user.target" ];
      wants = [ "kokoro-tts.service" ];
      after = [ "network.target" "kokoro-tts.service" ];
      environment = {
        CLOCK_HOST = "127.0.0.1";
        CLOCK_PORT = toString cfg.port;
        CLOCK_PREFIX = "/music";
        WEB_DIR = "${./web}";
        CONFIG_FILE = "${appConfig}";
        # The clock's private birthdays file; Music Time has none.
        PRIVATE_EVENTS = "${stateDir}/none.json";
        CACHE_DIR = "${stateDir}/speech";
        KOKORO_URL = "http://127.0.0.1:8880/v1/audio/speech"; # modules/tutor
        KOKORO_VOICE = t.voice;
        KOKORO_SPEED = toString t.speed;
      };
      serviceConfig = {
        ExecStart = "${pkgs.python3}/bin/python3 ${../clock-calendar/clock-server.py}";
        DynamicUser = true;
        StateDirectory = "music-time";
        Restart = "on-failure";
        RestartSec = 5;
        PrivateTmp = true;
        ProtectHome = true;
        ProtectSystem = "strict";
        NoNewPrivileges = true;
        RestrictAddressFamilies = [ "AF_INET" "AF_INET6" ];
      };
    };
  };
}
