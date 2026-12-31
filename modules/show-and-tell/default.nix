# Show and Tell for the tutor (README, "Show and Tell").
#
#   Show and Tell   an Open WebUI pipe (show-and-tell.py) next to the tutor,
#                   installed by sync-show-and-tell.py before every start.
#                   She presses the speech bubble in Sketch on her laptop;
#                   this fetches that page from the laptop's kid-remote, shows
#                   it, and writes down what she says about it. Picture and
#                   words go on today's page of My Diary (modules/journal).
#
# Needs: the tutor, My Diary (its storage and the `diary` command), and the
# laptop link set up for Story Time (settings.stories.laptop: kidbook's
# kid-remote address and token).
{ config, lib, pkgs, settings, ... }:
let
  st = settings.showTell or { enable = false; };
  t = settings.tutor;
  j = settings.journal or { enable = false; };
  s = settings.stories or { enable = false; };
  engine = import ../engine.nix { inherit lib settings; };

  owui = config.services.open-webui.package;
  owuiPython = pkgs.python3.withPackages (ps: [ (ps.toPythonModule owui) ]);
in
lib.mkIf (st.enable && t.enable) {
  assertions = [
    {
      assertion = j.enable;
      message = "settings.showTell needs settings.journal.enable = true: show and tell pictures go in her diary.";
    }
    {
      assertion = s.enable && (s.laptop or null) != null;
      message = "settings.showTell needs the laptop link in settings.stories.laptop (and stories.enable = true): that's how it fetches her Sketch pages.";
    }
  ];

  # JOURNAL_DIR and the laptop's STORYBOOK_LAPTOP_URL / _TOKEN come from
  # modules/journal and modules/stories.
  services.open-webui.environment = {
    SHOWTELL_ID = "showtell"; # kidbook's Sketch opens <tutor>/?model=showtell
    SHOWTELL_NAME = st.name;
    SHOWTELL_PIPE_FILE = "${./show-and-tell.py}";
    SHOWTELL_SUGGESTIONS = builtins.toJSON st.suggestions;
    SHOWTELL_LLM_MODEL = engine.model; # the default engine's model name (modules/engine.nix)
  };

  systemd.services.open-webui = {
    restartTriggers = [ ./show-and-tell.py ./sync-show-and-tell.py ];
    serviceConfig.ExecStartPre = [ "-${owuiPython}/bin/python ${./sync-show-and-tell.py}" ];
  };
}
