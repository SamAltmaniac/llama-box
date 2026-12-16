# Screen time for the child's laptop (kidbook): a daily allowance, a
# screens-off time and a morning time, wiggle breaks, and a gentle wind-down,
# all enforced on the laptop itself (works offline, survives reboots and
# clock changes). Settings: `screenTime` in hosts/kidbook/settings.nix.
# How it works and the parent's commands: docs/kidbook.md, "Screen time".
#
#   screen-time.service        (root) ./screen_time.py daemon: counts her
#                              minutes, locks, closes her apps when time is up,
#                              lets the laptop sleep, fetches the spoken lines
#   screen-time-agent          (her session) ./agent.py: the full-screen
#                              "all done" / "goodnight" / wiggle-break pages,
#                              reminders with the tutor's voice, the warmer
#                              screen before bedtime, the 🔑 grown-up pad
#   screen-time                the parent's command (sudo, no password for the
#                              parent), also over SSH from llama
#   /run/screen-time/bar       the countdown in her top bar (modules/kid-desktop)
{ config, lib, pkgs, settings, ... }:
let
  st = settings.screenTime or { enable = false; };
  kid = settings.kid.name;
  parent = settings.parent.name;

  # The tutor's origin on llama: the spoken lines come from Clock & Calendar's
  # /speak there (modules/clock-calendar), in the tutor's Kokoro voice.
  urlParts = builtins.match "(https?://[^/]+)(/.*)?" settings.tutorUrl;
  tutorOrigin = builtins.elemAt urlParts 0;

  c = {
    fg = "#ffffff"; dim = "#3e3549"; mint = "#74dfc4";
    yellow = "#ffe261"; red = "#ff3e7b"; purple = "#b381c5";
  };

  apps = [ "firefox" "tuxpaint" "gcompris-qt" "sketchbook" "zathura" "mpv" ];

  daemonConfig = pkgs.writeText "screen-time.json" (builtins.toJSON {
    user = kid;
    minutes = st.minutes;
    morning = st.morning;
    screensOff = st.screensOff;
    weekendDays = st.weekendDays;
    windDown = st.windDown;
    warnings = st.warnings;
    breaks = st.breaks;
    idleMinutes = st.idleMinutes;
    sleepAfter = st.sleepAfter;
    closeApps = apps;
    speakUrl = if st.speak or true then "${tutorOrigin}/clock/speak" else "";
    colours = c;
  });

  chime = "${pkgs.sound-theme-freedesktop}/share/sounds/freedesktop/stereo/complete.oga";

  python = pkgs.python3;

  # The parent's command, and the two her bar buttons run (say-left, grownup).
  cli = pkgs.writeShellScriptBin "screen-time" ''
    export SCREEN_TIME_MPV=${pkgs.mpv}/bin/mpv
    export SCREEN_TIME_CHIME=${chime}
    exec ${python}/bin/python3 -I ${./screen_time.py} "$@"
  '';

  agent = pkgs.stdenvNoCC.mkDerivation {
    pname = "screen-time-agent";
    version = "1";
    src = ./agent.py;
    dontUnpack = true;
    nativeBuildInputs = [ pkgs.wrapGAppsHook3 pkgs.gobject-introspection ];
    buildInputs = [
      pkgs.gtk3
      (pkgs.python3.withPackages (ps: [ ps.pygobject3 ps.pycairo ]))
    ];
    installPhase = ''
      install -Dm755 $src $out/bin/screen-time-agent
      patchShebangs $out/bin/screen-time-agent
    '';
    meta.mainProgram = "screen-time-agent";
  };

  hhmm = s: s == null || builtins.match "([01][0-9]|2[0-3]):[0-5][0-9]" s != null;
  days = [ "Mon" "Tue" "Wed" "Thu" "Fri" "Sat" "Sun" ];
in
{
  config = lib.mkIf st.enable {
    assertions = [
      {
        assertion = urlParts != null;
        message = "hosts/kidbook/settings.nix: tutorUrl must look like https://host[:port]/";
      }
      {
        assertion = hhmm st.morning && hhmm st.screensOff.weekday && hhmm st.screensOff.weekend;
        message = "settings.screenTime: morning and screensOff times are \"HH:MM\" (24-hour) or null.";
      }
      {
        assertion = lib.all (d: builtins.elem d days) st.weekendDays;
        message = "settings.screenTime.weekendDays: use Mon Tue Wed Thu Fri Sat Sun.";
      }
      {
        assertion = st.minutes.weekday > 0 && st.minutes.weekend > 0
          && st.breaks.every >= 0 && st.breaks.length >= 0;
        message = "settings.screenTime: minutes must be above 0; breaks.every/length 0 or more (0 = no breaks).";
      }
    ];

    environment.systemPackages = [ cli ];

    # The parent runs `sudo screen-time ...` without a password (also over SSH
    # from llama). Only that one command.
    security.sudo.extraRules = [{
      users = [ parent ];
      commands = [{
        command = "/run/current-system/sw/bin/screen-time";
        options = [ "NOPASSWD" ];
      }];
    }];

    systemd.services.screen-time = {
      description = "Screen time limits for ${kid}";
      wantedBy = [ "multi-user.target" ];
      after = [ "systemd-logind.service" "network.target" ];
      path = [ pkgs.systemd pkgs.procps ];
      environment.SCREEN_TIME_CONFIG = "${daemonConfig}";
      serviceConfig = {
        ExecStart = "${python}/bin/python3 -I ${./screen_time.py} daemon";
        Restart = "always";
        RestartSec = 2;
        StateDirectory = "screen-time";
        StateDirectoryMode = "0711"; # speech/ inside is readable, state.json is not
        RuntimeDirectory = "screen-time";
        RuntimeDirectoryMode = "0755";
      };
    };

    systemd.user.services.screen-time-agent = {
      description = "Screen time: overlay, reminders and wind-down";
      wantedBy = [ "graphical-session.target" ];
      partOf = [ "graphical-session.target" ];
      after = [ "graphical-session.target" ];
      unitConfig.ConditionUser = kid;
      environment = {
        GDK_SCALE = "2";
        GDK_DPI_SCALE = "0.5";
        SCREEN_TIME_MPV = "${pkgs.mpv}/bin/mpv";
        SCREEN_TIME_SCT = "${pkgs.sct}/bin/sct";
        SCREEN_TIME_XPRINTIDLE = "${pkgs.xprintidle}/bin/xprintidle";
        SCREEN_TIME_CHIME = chime;
        SCREEN_TIME_APPS = lib.concatStringsSep " " apps;
        SCREEN_TIME_WARM_K = toString (st.warmest or 3400);
        # After a grown-up unlocks, an empty screen gets the tutor back.
        SCREEN_TIME_ON_UNLOCK = "/run/current-system/sw/bin/kid-open tutor";
      };
      serviceConfig = {
        ExecStart = "${agent}/bin/screen-time-agent";
        Restart = "always";
        RestartSec = 2;
      };
    };
  };
}
