# Story time: picture books for the tutor (README, "Story time").
#
#   storybook        command for the parent: download a book from the
#                    allow-list in settings.nix, split it into pages, plan
#                    and paint a picture per page, review, approve
#   Story Time       an Open WebUI pipe (story-time.py) next to the tutor,
#                    installed by sync-stories.py before every start: reads
#                    approved books aloud page by page and talks about them
#   /stories/        approved books' pictures, served by Tailscale on the
#                    tutor's own HTTPS address (modules/remote-access.nix)
#
# Pictures are painted ahead of time, never while she reads, so reading needs
# no GPU memory beyond the LLM's and works offline.
{ config, lib, pkgs, settings, ... }:
let
  s = settings.stories or { enable = false; };
  t = settings.tutor;
  llm = settings.llm;
  engine = import ../engine.nix { inherit lib settings; };

  stateDir = "/var/lib/storybook";
  publicDir = "${stateDir}/public";
  urlPath = "/stories";
  pipeId = "storytime";

  # stable-diffusion.cpp with CUDA (sm_120 via nixpkgs.config). Only used by
  # `storybook paint` when stories.images.backend = "local".
  sdcpp = pkgs.stable-diffusion-cpp.override { cudaSupport = true; };

  python = pkgs.python3.withPackages (ps: [ ps.pillow ps.pymupdf ]);

  owui = config.services.open-webui.package;
  owuiPython = pkgs.python3.withPackages (ps: [ (ps.toPythonModule owui) ]);

  storybookConfig = pkgs.writeText "storybook.json" (builtins.toJSON {
    inherit stateDir;
    inherit (s) books wordsPerPage images;
    llmUrl = "http://127.0.0.1:${toString engine.port}/v1";
    llmModel = engine.model;
    llmKeyFile = settings.remote.apiKeyFile;
    reviewPort = 4445;
    hf = lib.getExe' pkgs.python3Packages.huggingface-hub "hf";
    tesseract = "${pkgs.tesseract}/bin/tesseract"; # words on scanned PDF pages
    sdServer = "${sdcpp}/bin/sd-server";
    imageModelDir = "${llm.modelDir}/storybook";
    # FLUX.2 [klein] 4B (Apache 2.0) for stable-diffusion.cpp: the distilled
    # 4-step model, its Qwen3 4B text encoder and the FLUX.2 VAE. ~9 GB.
    imageWeights = {
      diffusion = [ "leejet/FLUX.2-klein-4B-GGUF" "flux-2-klein-4b-Q8_0.gguf" ];
      llm = [ "unsloth/Qwen3-4B-GGUF" "Qwen3-4B-Q8_0.gguf" ];
      vae = [ "Comfy-Org/flux2-klein-4B" "split_files/vae/flux2-vae.safetensors" ];
    };
  });

  storybook = pkgs.writeShellScriptBin "storybook" ''
    # Reads the LLM's API key, stops/starts the engine for local painting and
    # writes ${stateDir}: runs as root.
    if [ "$(id -u)" != 0 ]; then
      exec sudo --preserve-env=EDITOR "$0" "$@"
    fi
    export STORYBOOK_CONFIG=${storybookConfig}
    export PATH=${lib.makeBinPath [ config.services.tailscale.package pkgs.systemd ]}:$PATH
    exec ${python}/bin/python3 -I ${./storybook.py} "$@"
  '';

  validName = n: builtins.match "[a-z0-9-]+" n != null;

  laptop = s.laptop or null;
  laptopEnv = "/run/storybook/laptop.env";
in
lib.mkIf (s.enable && t.enable) {
  assertions = [
    {
      assertion = builtins.elem s.images.backend [ "local" "cloud" ];
      message = "settings.stories.images.backend must be \"local\" or \"cloud\"";
    }
    {
      assertion = lib.all (b: b ? gutenberg || b ? pdf) (builtins.attrValues s.books);
      message = "settings.stories.books: every book needs `gutenberg = <number>;` or `pdf = \"/path/to/book.pdf\";`";
    }
    {
      assertion = lib.all validName (builtins.attrNames s.books);
      message = "settings.stories.books: names may only use a-z, 0-9 and -";
    }
  ];

  environment.systemPackages = [ storybook ];

  systemd.tmpfiles.rules = [
    "d ${stateDir} 0755 root root -"
    "d ${stateDir}/books 0750 root root -"
    "d ${publicDir} 0755 root root -"
  ];

  services.open-webui.environment = {
    STORYBOOK_ID = pipeId;
    STORYBOOK_NAME = s.name;
    STORYBOOK_PIPE_FILE = "${./story-time.py}";
    STORYBOOK_LIBRARY = publicDir;
    STORYBOOK_URL = urlPath;
    STORYBOOK_BOOKS = builtins.toJSON (builtins.attrNames s.books);
    STORYBOOK_LLM_MODEL = engine.model;
    STORYBOOK_LAPTOP_URL = if laptop != null then laptop.url else "";
    # New accounts get the tutor and Story Time in the sidebar.
    DEFAULT_PINNED_MODELS = "tutor,${pipeId}";
  };

  systemd.services.open-webui = {
    restartTriggers = [ ./story-time.py ./sync-stories.py ];
    wants = lib.optional (laptop != null) "storybook-laptop-env.service";
    after = lib.optional (laptop != null) "storybook-laptop-env.service";
    serviceConfig.ExecStartPre = [ "-${owuiPython}/bin/python ${./sync-stories.py}" ];
    # The laptop's token, if copied over ("-": fine while it isn't).
    serviceConfig.EnvironmentFile = lib.optional (laptop != null) "-${laptopEnv}";
  };

  # Open WebUI runs as a dynamic user that can't read root's files, so the
  # token is handed over in an env file under /run on every start.
  systemd.services.storybook-laptop-env = lib.mkIf (laptop != null) {
    description = "Story Time: token for the laptop's kid-remote";
    serviceConfig.Type = "oneshot";
    script = ''
      umask 077
      mkdir -p ${dirOf laptopEnv}
      if [ -s ${laptop.tokenFile} ]; then
        echo "STORYBOOK_LAPTOP_TOKEN=$(tr -d '[:space:]' < ${laptop.tokenFile})" > ${laptopEnv}
      else
        rm -f ${laptopEnv}
      fi
    '';
  };
}
