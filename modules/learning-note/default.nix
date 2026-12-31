# Weekly note for the parent (README, "Weekly note"): what she asked about,
# read and practised during the week, and anything worth a chat.
#
#   learning-note        command (runs as root): show, list, make
#   timers               Sunday evening: this week's note; early Monday: the
#                        same week again, so Sunday evening is in it too
#   Weekly Note          an Open WebUI pipe (note-pipe.py) that only admin
#                        accounts can see: shows the notes and answers
#                        questions about a week, in the tutor you already use
#
# Every count, list and quote is worked out by learning-note.py from what the
# activities recorded; the local model only words a short opening, sorts her
# questions into topics and suggests chat ideas, and what it writes is checked
# against the counts. Notes stay on this box: /var/lib/learning-note (root
# only), plus a copy in Open WebUI's state directory for the Weekly Note.
#
# Other activities add themselves with one feed (a JSON-lines file or URL,
# one line per thing she did): services.learning-note.feeds.<name>. See
# README, "Adding an activity".
{ config, lib, pkgs, settings, ... }:
let
  n = settings.learningNote or { enable = false; };
  t = settings.tutor or { enable = false; };
  cc = settings.clockCalendar or { enable = false; };
  engine = import ../engine.nix { inherit lib settings; }; # Basalt or llama-server
  cfg = config.services.learning-note;

  pipeId = "weekly-note";
  notesDir = "/var/lib/learning-note";
  webuiData = "${config.services.open-webui.stateDir}/data";
  copyDir = "${webuiData}/learning-notes";

  owui = config.services.open-webui.package;
  owuiPython = pkgs.python3.withPackages (ps: [ (ps.toPythonModule owui) ]);

  env = {
    NOTES_DIR = notesDir;
    WEBUI_DATA = webuiData;
    COPY_DIR = copyDir;
    JOURNAL_DIR = "${webuiData}/journal"; # modules/journal
    STORY_LIBRARY = "/var/lib/storybook/public"; # modules/stories
    STORY_URL = "/stories";
    LLM_URL = "http://127.0.0.1:${toString engine.port}/v1";
    LLM_MODEL = engine.model;
    LLM_KEY_FILE = if settings.remote.apiKeyFile != null then settings.remote.apiKeyFile else "";
    BEDTIME = n.bedtime or "18:30,19:00";
    TUTOR_ID = "tutor";
    STORIES_ID = "storytime";
    MATHS_ID = "maths";
    JOURNAL_ID = "journal";
    FEEDS = builtins.toJSON cfg.feeds;
  };

  learning-note = pkgs.writeShellScriptBin "learning-note" ''
    # Reads Open WebUI's and the activities' state directories: runs as root.
    if [ "$(id -u)" != 0 ]; then
      exec sudo "$0" "$@"
    fi
    ${lib.concatStrings (lib.mapAttrsToList (k: v: "export ${k}=${lib.escapeShellArg v}\n") env)}
    exec ${pkgs.python3}/bin/python3 -I ${./learning-note.py} "$@"
  '';

  service = args: {
    description = "Weekly learning note for the parent";
    after = [ "open-webui.service" engine.unit ];
    serviceConfig = {
      Type = "oneshot";
      ExecStart = "${learning-note}/bin/learning-note make ${args}";
      UMask = "0077";
      Nice = 10;
      TimeoutStartSec = "30min"; # the model's wording can take a while
    };
  };
in
{
  options.services.learning-note.feeds = lib.mkOption {
    type = lib.types.attrsOf (lib.types.submodule {
      options = {
        title = lib.mkOption { type = lib.types.str; description = "Activity name in the note."; };
        path = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          description = "JSON-lines file on this box (read as root).";
        };
        url = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          description = "Or: a URL that returns the JSON lines (e.g. a service on her laptop).";
        };
        tokenFile = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          description = "File with a bearer token for url.";
        };
      };
    });
    default = { };
    description = ''
      Records from activities outside the tutor's chats, one JSON object per
      line: {"time": ISO 8601 or epoch seconds, "item": what she did,
      "ok": true/false (optional), "first_try": true/false (optional),
      "said": her own words (optional), "child": account name (only needed
      with more than one child)}.
    '';
  };

  config = lib.mkIf (n.enable && t.enable) {
    environment.systemPackages = [ learning-note ];

    systemd.tmpfiles.rules = [ "d ${notesDir} 0700 root root -" ];

    # Clock & Calendar logs each game question (modules/clock-calendar).
    services.learning-note.feeds.clock = lib.mkIf (cc.enable or false) {
      title = "Clock & Calendar";
      path = "/var/lib/clock-calendar/progress.jsonl";
    };

    systemd.services.learning-note = service "";
    systemd.services.learning-note-final = service "--last-week";

    systemd.timers.learning-note = {
      wantedBy = [ "timers.target" ];
      timerConfig = { OnCalendar = n.when or "Sun 18:00"; Persistent = true; };
    };
    systemd.timers.learning-note-final = {
      wantedBy = [ "timers.target" ];
      timerConfig = { OnCalendar = "Mon 03:00"; Persistent = true; };
    };

    # "Make it now" in the Weekly Note: the pipe (running as Open WebUI's
    # user) touches a file; this starts the root service.
    systemd.paths.learning-note-request = {
      wantedBy = [ "multi-user.target" ];
      pathConfig = {
        PathModified = "${copyDir}/make-request";
        Unit = "learning-note.service";
      };
    };

    services.open-webui.environment = {
      LEARNING_NOTE_ID = pipeId;
      LEARNING_NOTE_NAME = n.name or "Weekly Note";
      LEARNING_NOTE_PIPE_FILE = "${./note-pipe.py}";
      LEARNING_NOTE_DIR = copyDir;
      LEARNING_NOTE_LLM_MODEL = engine.model;
    };

    systemd.services.open-webui = {
      restartTriggers = [ ./note-pipe.py ./sync-note.py ];
      serviceConfig.ExecStartPre = [ "-${owuiPython}/bin/python ${./sync-note.py}" ];
    };
  };
}
