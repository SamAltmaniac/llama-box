# Clock & Calendar for a young child, next to the tutor (modules/tutor):
#   - a live analog clock that says the time out loud
#   - today's calendar page, this month, and sleeps until special days
#   - lessons and games: o'clock, half past, quarter past/to, counting by
#     fives; days of the week, reading the calendar, months and seasons,
#     counting sleeps
#
# Code picks every time and date, draws it, and checks her answer
# (web/app.js); the language model is not involved, so it can't be wrong
# about a clock face. Sentences are spoken by the tutor's Kokoro voice
# through clock-server.py, which caches each one on disk.
#
# Published tailnet-only at https://<host>.<tailnet>.ts.net:<tutor port>/clock/
# by modules/remote-access.nix. Settings: settings.clockCalendar.
{ config, lib, pkgs, settings, ... }:
let
  t = settings.tutor or { enable = false; };
  cc = settings.clockCalendar or { enable = false; };
  cfg = config.services.clock-calendar;
  stateDir = "/var/lib/clock-calendar";

  appConfig = pkgs.writeText "clock-calendar.json" (builtins.toJSON {
    hemisphere = cc.hemisphere or "south";
    weekStartsOn = cc.weekStartsOn or "monday";
    events = cc.events or [ ];
  });
in
{
  options.services.clock-calendar.port = lib.mkOption {
    type = lib.types.port;
    default = 8095;
    description = "Local port of the Clock & Calendar server (127.0.0.1 only).";
  };

  config = lib.mkIf (t.enable && cc.enable) {
    assertions = [{
      assertion = builtins.elem (cc.hemisphere or "south") [ "south" "north" ]
        && builtins.elem (cc.weekStartsOn or "monday") [ "monday" "sunday" ];
      message = "settings.clockCalendar: hemisphere is \"south\" or \"north\", weekStartsOn is \"monday\" or \"sunday\".";
    }];

    systemd.services.clock-calendar = {
      description = "Clock & Calendar lessons for the tutor";
      wantedBy = [ "multi-user.target" ];
      wants = [ "kokoro-tts.service" ];
      after = [ "network.target" "kokoro-tts.service" ];
      environment = {
        CLOCK_HOST = "127.0.0.1";
        CLOCK_PORT = toString cfg.port;
        WEB_DIR = "${./web}";
        CONFIG_FILE = "${appConfig}";
        PRIVATE_EVENTS = "${stateDir}/events.json";
        CACHE_DIR = "${stateDir}/speech";
        PROGRESS_FILE = "${stateDir}/progress.jsonl"; # read by modules/learning-note
        KOKORO_URL = "http://127.0.0.1:8880/v1/audio/speech"; # modules/tutor
        KOKORO_VOICE = t.voice;
        KOKORO_SPEED = toString t.speed;
      };
      serviceConfig = {
        ExecStart = "${pkgs.python3}/bin/python3 ${./clock-server.py}";
        DynamicUser = true;
        StateDirectory = "clock-calendar";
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
