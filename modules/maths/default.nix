# Maths Time: a maths game for a five-year-old, next to the tutor
# (README, "Maths Time").
#
#   maths-time.py    an Open WebUI pipe, installed by sync-maths.py before
#                    every start. It makes every question, works out every
#                    answer and checks hers in plain code; the local LLM only
#                    answers when she says something that isn't an answer,
#                    and its reply is dropped if it states a wrong sum.
#
# Needs no GPU memory beyond the LLM's, no internet and no extra service.
{ config, lib, pkgs, settings, ... }:
let
  mt = settings.maths or { enable = false; };
  t = settings.tutor;
  engine = import ../engine.nix { inherit lib settings; };
  pipeId = "maths";

  owui = config.services.open-webui.package;
  owuiPython = pkgs.python3.withPackages (ps: [ (ps.toPythonModule owui) ]);
in
lib.mkIf (mt.enable && t.enable) {
  assertions = [{
    assertion = builtins.elem mt.startLevel [ 1 2 3 ];
    message = "settings.maths.startLevel must be 1, 2 or 3";
  }];

  services.open-webui.environment = {
    MATHS_ID = pipeId;
    MATHS_NAME = mt.name;
    MATHS_PIPE_FILE = "${./maths-time.py}";
    MATHS_START_LEVEL = toString mt.startLevel;
    MATHS_LLM_MODEL = engine.model;
  };

  systemd.services.open-webui = {
    restartTriggers = [ ./maths-time.py ./sync-maths.py ];
    serviceConfig.ExecStartPre = [ "-${owuiPython}/bin/python ${./sync-maths.py}" ];
  };
}
