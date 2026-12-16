# Diary for the tutor (README, "Diary").
#
#   My Diary     an Open WebUI pipe (diary.py) next to the tutor, installed
#                by sync-journal.py before every start. She tells it about
#                her day; it writes her words down under today's date and,
#                when she asks, reads a day back as a short diary page
#                written in her voice by the local LLM.
#   diary        command for the parent: list days, read a day, remove one
#
# Entries live in Open WebUI's own state directory, on this box only:
# /var/lib/open-webui/data/journal/<account id>/<YYYY-MM-DD>.json
{ config, lib, pkgs, settings, ... }:
let
  j = settings.journal or { enable = false; };
  t = settings.tutor;
  llm = settings.llm;

  journalDir = "${config.services.open-webui.stateDir}/data/journal";

  owui = config.services.open-webui.package;
  owuiPython = pkgs.python3.withPackages (ps: [ (ps.toPythonModule owui) ]);

  diary = pkgs.writeShellScriptBin "diary" ''
    # Open WebUI's state directory belongs to its dynamic user: runs as root.
    if [ "$(id -u)" != 0 ]; then
      exec sudo "$0" "$@"
    fi
    export JOURNAL_DIR=${journalDir}
    exec ${pkgs.python3}/bin/python3 -I ${./diary-cli.py} "$@"
  '';
in
lib.mkIf (j.enable && t.enable) {
  environment.systemPackages = [ diary ];

  services.open-webui.environment = {
    JOURNAL_ID = "journal";
    JOURNAL_NAME = j.name;
    JOURNAL_PIPE_FILE = "${./diary.py}";
    JOURNAL_DIR = journalDir;
    JOURNAL_DAYS_BACK = toString j.daysBack;
    JOURNAL_SUGGESTIONS = builtins.toJSON j.suggestions;
    JOURNAL_LLM_MODEL = llm.model; # llama-server runs with --alias <model name>
  };

  systemd.services.open-webui = {
    restartTriggers = [ ./diary.py ./sync-journal.py ];
    serviceConfig.ExecStartPre = [ "-${owuiPython}/bin/python ${./sync-journal.py}" ];
  };
}
