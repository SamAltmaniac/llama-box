# Everything machine-specific lives here. Edit this file before installing.
{
  hostName = "llama";
  timeZone = "Australia/Sydney";

  user = {
    name = "eric";
    # Public keys allowed to SSH in as the user.
    sshKeys = [
      # "ssh-ed25519 AAAA... you@laptop"
    ];
    # Used until you run `passwd`. Change it.
    initialPassword = "changeme";
  };

  # Install target. Use the stable by-id path: `ls -l /dev/disk/by-id/`
  disk = "/dev/disk/by-id/CHANGE-ME";

  gpus = {
    # Optional per-card power caps in watts, applied at boot with
    # `nvidia-smi -i <bus id> -pl <W>`. Keys are PCI bus IDs exactly as
    # nvidia-smi prints them:
    #   nvidia-smi --query-gpu=index,name,pci.bus_id,power.default_limit,power.min_limit,power.max_limit --format=csv
    # Token generation is memory-bound, so a modest cap costs a few % tok/s
    # (prompt processing a bit more). Empty = stock limits.
    powerLimits = {
      # "00000000:0A:00.0" = 200; # RTX 5070, stock 250 W
      # "00000000:0B:00.0" = 150; # RTX 5060 Ti, stock 180 W
    };
  };

  llm = {
    # llama's 4-SSD array, mounted here by the host's local config. Models read
    # while answering (Basalt's experts and n-gram rows) need its speed.
    modelDir = "/models";

    # true = mount a RAID 0 array of SATA SSDs (filesystem label "models") at
    # modelDir. Create the array once first: see README, "Model storage".
    modelArray = false;

    # Which entry of `models` llama-server runs. Switch by changing this and
    # rebuilding; the GGUF is downloaded on first use into modelDir/<name>/.
    model = "qwen4-35b";

    # Model profiles. Sizes are from the Hugging Face file lists (Dec 2026).
    #   repo     Hugging Face repo
    #   include  download patterns (a whole subfolder for split GGUFs)
    #   file     the GGUF to load (first part, for split files)
    #   context  context size for this model
    #   args     extra llama-server flags for this model only
    #   draft    optional: a speculative-decoding draft GGUF in the same folder
    #   mmproj   optional: a vision projector GGUF in the same folder (images)
    models = {
      # Qwen4-35B-A3B: 35B total / 3B active MoE, + 20B n-gram embedding + 2B MTP.
      # UD-Q5_K_XL = 43.2 GB in two parts. The n-gram table (per_layer_token_embd)
      # stays memory-mapped in host RAM; the rest is a little more than the
      # ~25 GB the two cards have free, so --fit keeps a few layers' experts in
      # RAM (estimate). MTP is built into every quant. Other quants:
      # UD-Q4_K_XL 36.2 GB (should fit on the GPUs entirely), UD-Q6_K_XL 52.2 GB,
      # Q8_0 60 GB.
      qwen4-35b = {
        repo = "unsloth/Qwen4-35B-A3B-GGUF";
        include = [ "UD-Q5_K_XL/*" ];
        file = "UD-Q5_K_XL/Qwen4-35B-A3B-UD-Q5_K_XL-00001-of-00002.gguf";
        # Cheap: only 10 of 40 layers keep a KV cache (2 KV heads, dim 256).
        context = 131072;
        # To put the n-gram table on a GPU (only with a smaller quant, after
        # checking sizes in the load log). Note: any --override-tensor turns
        # off --fit's automatic placement.
        #   [ "--override-tensor" "per_layer_token_embd=CUDA0" ]  # CUDA0 = 5060 Ti
        args = [ ];
      };

      # Inkling 2 Mini (Thinking Machines, Nov 2026, Apache 2.0): looped MoE,
      # 26.4B total / 3.4B active; middle 12 layers run 3x per token.
      # Q8_0 = 27.8 GB: a few GB of experts stay in RAM (--fit).
      # Use ggml-org's GGUF: Unsloth's root-folder files use a looped layout
      # only their llama.cpp fork loads.
      inkling-2-mini = {
        repo = "ggml-org/Inkling-2-Mini-GGUF";
        include = [ "Inkling-2-Mini-Q8_0.gguf" ];
        file = "Inkling-2-Mini-Q8_0.gguf";
        context = 65536;
        args = [ ];
      };

      # Gemma 4 26B-A4B (Google, Apache 2.0): MoE, 25.2B total / 3.8B active,
      # 128 experts (8 + 1 shared), up to 256K context. Q8_0 = 26.9 GB: a few
      # GB of experts stay in RAM (--fit).
      gemma-4-26b = {
        repo = "unsloth/gemma-4-26B-A4B-it-GGUF";
        include = [ "gemma-4-26B-A4B-it-Q8_0.gguf" ];
        file = "gemma-4-26B-A4B-it-Q8_0.gguf";
        context = 131072;
        args = [ ];
      };

      # Muse Glimmer 30B (Meta, Aug 2026, Apache 2.0): DENSE 29.6B, agent/tool
      # tuned. Every token reads all weights, so it's the slowest profile.
      # Dense layers that spill to the CPU are very slow, so the quant must fit
      # in VRAM with its (larger, dense) KV cache: UD-Q5_K_XL = 21.8 GB.
      # (UD-Q6_K_XL is 26.3 GB, too big for ~25 GB free.)
      muse-glimmer-30b = {
        repo = "unsloth/Muse-Glimmer-30B-GGUF";
        include = [ "Muse-Glimmer-30B-UD-Q5_K_XL.gguf" ];
        file = "Muse-Glimmer-30B-UD-Q5_K_XL.gguf";
        context = 32768;
        args = [ ];
      };

      # Muse Glimmer 1.5 (Meta, 2026-12-18, Apache 2.0): the same dense 30B
      # with much better coding/agent training; text + image input. Meta's
      # own GGUF: its 4-bit weights are quantization-aware trained, and the
      # Q4_K file keeps those exact codes, so this 4-bit is as good as it
      # gets (15.7 GB). Plus the DFlash-2 drafter (1.88 GB, speculative
      # decoding: several tokens per step, same output) and the vision
      # projector (1.66 GB). ~19.2 GB in all, split across both cards.
      # Context is an estimate for what fits beside it: if it runs out of
      # VRAM at start, drop to 32768.
      "muse-glimmer-1.5" = {
        repo = "meta-models/Muse-Glimmer-1.5-30B-GGUF";
        include = [
          "Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf"
          "dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf"
          "mmproj-Muse-Glimmer-1.5-30B-INT4.gguf"
        ];
        file = "Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf";
        draft = "dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf";   # optional: drafter
        mmproj = "mmproj-Muse-Glimmer-1.5-30B-INT4.gguf";       # optional: images
        context = 65536;
        # Flags from Meta's GETTING_STARTED.md. DFlash needs a recent
        # llama.cpp (`nix flake update llama-cpp`). Sampling = Meta's
        # defaults; a client's own temperature (e.g. the tutor's) still wins.
        args = [
          "--spec-type" "draft-dflash" "--spec-draft-n-max" "15"
          "-ngld" "999"
          "--image-max-tokens" "4096"
          "--temp" "1.0" "--top-p" "0.95" "--top-k" "64"
        ];
      };
    };

    port = 8080;

    # Which GPUs llama-server uses, in order. Names are nvidia-smi's indices
    # (PCI bus order; the service sets CUDA_DEVICE_ORDER=PCI_BUS_ID so CUDA
    # agrees): check with
    #   nvidia-smi --query-gpu=index,name,pci.bus_id,pcie.link.width.current --format=csv
    # Put the card on the fastest link first: when experts are kept in RAM,
    # prompt processing copies them to the FIRST card for every batch.
    # On this box: CUDA0 = RTX 5060 Ti (riser), CUDA1 = RTX 5070 (x16).
    # null = all cards in index order.
    devices = [ "CUDA1" "CUDA0" ];

    # null = llama.cpp's --fit places layers by each card's free memory,
    # leaving 1 GB spare per card, and keeps MoE experts in RAM if the model
    # doesn't fit. Or a manual split, one number per card in `devices` order
    # (5070 then 5060 Ti here), e.g. "11,15". A manual split turns --fit's
    # placement off.
    tensorSplit = null;

    # Extra llama-server flags for every model.
    extraArgs = [ ];
  };

  # Basalt (modules/basalt, README "Basalt"): the default engine, with its own
  # model packs. One Basalt server holds every model below; a request's
  # `model` (the alias) picks one and Basalt swaps on the fly, one loaded at
  # a time. It and llama-server never run at once:
  # `sudo systemctl start basalt` stops llama-server, and
  # `sudo systemctl start llama-server` stops Basalt.
  basalt = {
    enable = true;

    # true = Basalt is the default engine: it starts at boot instead of
    # llama-server, and the tutor, diary, Story Time, Maths Time, OpenCode and
    # the bar's llm dot use it, with the first model below. false = all of
    # that goes back to llama-server and `llm.model`. (`remote.expose`
    # publishes llama-server's port either way.)
    autostart = true;

    # Its own port, next to llama-server's.
    port = 8081;

    # Packs, downloaded once each into <llm.modelDir>/basalt/ (235 GB for all
    # seven). Comment one out to skip it; delete its .basalt file to free
    # the space. The first one is loaded when the server starts, and is the
    # one the tutor and the other apps use while Basalt is the default.
    #
    # Cards are nvidia-smi indices: "0" = 5060 Ti 16 GB on the x1 riser,
    # "1" = 5070 12 GB on x16. In a list the first is the main card: it runs
    # every layer and reads experts that spill to RAM, so it is the 5070.
    # "peer": the other card holds the experts the main card has no room
    # for and computes them in place, so only activations cross the x1 link.
    # `settings` are Basalt's per-model keys (docs/configuration/index.md).
    models = [
      {
        # Qwen4-35B-A3B, NVFP4: 34.4 GB. All experts on the two cards; the
        # n-gram table (~10.7 GiB) is read from the array as it runs
        # ("ple-io": "direct"; "ram" would lock it in RAM, too tight here).
        alias = "qwen4-35b-basalt";
        repo = "jesdga/Qwen4-35B-A3B-Basalt";
        file = "Qwen4-35B-A3B-NVFP4.basalt";
        settings = {
          gpu = "1,0";
          gpu-mode = "peer";
          max-context = 65536;
          kv = "int8";
          ple-io = "direct";
        };
      }
      # Uncensored Qwen4 (community "Unbound" abliterated pack, same size and
      # layout as the official one; Apache-2.0). Uncomment to download it and
      # serve it beside the official model. Never put it first
      # in this list: the first model is the one the tutor uses.
      # {
      #   alias = "qwen4-35b-unbound-basalt";
      #   repo = "nokeepai/Qwen4-35B-A3B-Unbound-Basalt";
      #   file = "Qwen4-35B-A3B-Unbound-NVFP4.basalt"; # 34.4 GB
      #   settings = {
      #     gpu = "1,0";
      #     gpu-mode = "peer";
      #     max-context = 65536;
      #     kv = "int8";
      #     ple-io = "direct";
      #   };
      # }
      {
        # Muse Glimmer 1.5 30B (dense), Meta's NVFP4 release with its DFlash 2
        # drafter: 19.3 GB, too big for one card. "split" divides the layers:
        # the 5070 (first) takes as many as it has room for, the 5060 Ti the
        # rest, and only activations cross the x1 link. Nothing in RAM but
        # the image and video reader (`vision`). Needs Basalt 0.10.0 or newer.
        alias = "muse-glimmer-1.5-basalt";
        repo = "jesdga/Muse-Glimmer-1.5-Basalt";
        file = "Muse-Glimmer-1.5-30B-NVFP4.basalt";
        settings = {
          gpu = "1,0";
          gpu-mode = "split";
          max-context = 131072;
          kv = "int8";
          vision = "dynamic";
        };
      }
      {
        # Mistral 5 Nano Preview 95B (7B active), MXFP4: 59.2 GB, more than
        # the cards and RAM hold together here, so the coldest experts are
        # read from the array as it runs (README "Mistral 5 Nano: will it
        # fit?"). Hence 2 GiB kept free in RAM (Basalt's default) instead of
        # the 4 GiB below: each GiB holds ~11 more of a layer's 512 experts.
        # Text only: `vision = "dynamic"` adds image input, for 3.1 GiB of RAM.
        # License: Mistral 5 Ecosystem Open-Weight (fine for personal use).
        alias = "mistral-5-nano-basalt";
        repo = "jesdga/Mistral-5-Nano-Basalt";
        file = "Mistral-5-Nano-Preview-MXFP4.basalt";
        settings = {
          gpu = "1,0";
          gpu-mode = "peer";
          max-context = 65536;
          kv = "int8";
          ram-reserve-mib = 2048;
        };
      }
      {
        # Inkling 2 Mini, NVFP4-MX8: 19.6 GB, fits on the two cards
        # (Inkling takes 2 cards at most).
        alias = "inkling-2-mini-basalt";
        repo = "jesdga/Inkling-2-Mini-Basalt";
        file = "Inkling-2-Mini-NVFP4-MX8.basalt";
        settings = {
          gpu = "1,0";
          gpu-mode = "peer";
          max-context = 65536;
        };
      }
      {
        # Gemma 4 26B-A4B: 18.4 GB. One card only (Gemma takes one): the
        # 5060 Ti, with the experts that don't fit in RAM.
        alias = "gemma-4-26b-basalt";
        repo = "jesdga/Gemma-4-Basalt";
        file = "Gemma-4-26B-A4B-it-NVFP4-F8.basalt";
        settings = {
          gpu = "0";
          max-context = 65536;
        };
      }
      {
        # Gemma 4 12B (dense, text only): 14.4 GB, whole on the 5060 Ti.
        alias = "gemma-4-12b-basalt";
        repo = "jesdga/Gemma-4-Basalt";
        file = "Gemma-4-12B-it-F8.basalt";
        settings = {
          gpu = "0";
          max-context = 65536;
        };
      }
      {
        # Qwen3.8-Flash-Next 177B (6B active), Unsloth UD-IQ1_S: 70.4 GB.
        # ~28 GB on the cards, hot experts in RAM, the rest read from the
        # array. Larger packs: UD-IQ2_XS 79.9 GB, UD-IQ3_XXS 87.6 GB.
        alias = "flash-next-basalt";
        repo = "jesdga/Qwen3.8-Flash-Next-Basalt";
        file = "Qwen3.8-FN-UD-IQ1_S.basalt";
        settings = {
          gpu = "1,0";
          gpu-mode = "peer";
          max-context = 65536;
          kv = "int8";
        };
      }
    ];

    # Engine settings for every model (a model without a setting skips it).
    # Sized for this 32 GB box with the tutor running: keep 4 GiB free for
    # the rest of the system, and a smaller page-locked checkpoint pool than
    # the 4 GiB default (one request runs at a time anyway).
    engineSettings = {
      ram-reserve-mib = 4096;
      checkpoint-pool-mib = 1024;
    };

    # Router settings (docs/configuration/models.md). One model loaded at a
    # time: they all want both cards. A swap ends one engine and loads the
    # next from the array (~1-2 min for the big ones).
    serverSettings = {
      max-loaded-models = 1;
    };
  };

  # Learning buddy for a child (modules/tutor, README "Tutor"): Open WebUI
  # with a locked tutor preset that answers out loud and listens, all on
  # this box. Her name is NOT set here (this repo is public): the prompt uses
  # the name on her Open WebUI account.
  tutor = {
    enable = true;

    # HTTPS port on https://<hostName>.<tailnet>.ts.net, your Tailscale
    # devices only (browsers only allow the microphone over HTTPS). Not 443,
    # 8443 or 10000: those are the ports Funnel can make public.
    httpsPort = 4443;

    # Name shown in the browser tab and model picker.
    presetName = "Learning Buddy";

    # Kokoro voice. bf_emma: British (RP) female, the clearest UK voice;
    # also bf_isabella, bf_alice, bf_lily (UK), af_heart (US, the most
    # natural overall), am_michael, bm_george. Speed 1.0 = normal.
    voice = "bf_emma";
    speed = 0.9;

    # Lower = fewer creative guesses about facts (0.3 suits a tutor).
    temperature = 0.3;

    # true = the model reasons privately before answering: more accurate,
    # but she waits a few seconds longer before it starts talking. Only the
    # answer is read aloud. Ignored by models without a thinking mode.
    thinking = true;

    # Whisper model for her speech, on the CPU: "base.en" is faster,
    # "small.en" understands young children better.
    whisperModel = "small.en";

    # Starter buttons on the empty chat screen.
    suggestions = [
      "Why is the sky blue?"
      "How do caterpillars turn into butterflies?"
      "Can you teach me a counting game?"
      "Where do rainbows come from?"
    ];
  };

  # Story time (modules/stories, README "Story time"): picture books for the
  # tutor. You prepare each book ahead with the `storybook` command (download,
  # split into pages, paint a picture per page, look through it, approve);
  # she then picks "Story Time" in the tutor and it reads the book aloud,
  # page by page, and answers her questions about it. Reading is offline.
  stories = {
    enable = true;

    # Name shown in the tutor's sidebar and model picker.
    name = "Story Time";

    # The allow-list: only these books can be prepared and shown to her.
    # Key = short name used with `storybook` (letters, digits, -).
    #   gutenberg  Project Gutenberg ebook number (gutenberg.org/ebooks/<n>)
    #   start/end  optional: only the text from the first line containing
    #              `start` up to (not including) the line containing `end`,
    #              to take one story or chapter out of a longer book
    #   pdf        instead of gutenberg: a PDF on this box (readable by root)
    #   pictures   for a pdf: "pdf" (default) = its own pages are the pictures,
    #              one story page per PDF page (picture books); "paint" = a
    #              text-only ebook, split into short pages and painted
    #   pages      for a pdf: which PDF pages, e.g. "3-28" (skip covers, notes)
    #   title, author   for a pdf: if its own metadata is missing or wrong
    # Read a book yourself before adding it: old children's books can have
    # frightening or dated passages. You can also edit a book's text before
    # its pictures are painted (`storybook edit <name>`).
    books = {
      peter-rabbit      = { gutenberg = 14838; };  # Beatrix Potter. A chase; mentions Father Rabbit "put in a pie".
      benjamin-bunny    = { gutenberg = 14407; };  # Potter. Gentle; a cat traps them under a basket for a while.
      tom-kitten        = { gutenberg = 14837; };  # Potter. Gentle.
      mrs-tiggy-winkle  = { gutenberg = 15137; };  # Potter. Very gentle.
      mrs-tittlemouse   = { gutenberg = 17089; };  # Potter. Very gentle.
      two-bad-mice      = { gutenberg = 45264; };  # Potter. Gentle mischief.
      jeremy-fisher     = { gutenberg = 15077; };  # Potter. A big fish nearly catches him.
      # One of your own PDFs, e.g.:
      # gruffalo = { pdf = "/home/eric/books/gruffalo.pdf"; pages = "2-30"; };
      # Left out on purpose (more frightening for a five-year-old):
      #   Jemima Puddle-Duck 14814 (a fox plans to eat her), Squirrel Nutkin
      #   14872, Mr. Tod 19805, Samuel Whiskers 15575, The Velveteen Rabbit
      #   11757 (illness, the toys are burnt).
    };

    # Her laptop (modules/kid-remote on kidbook): Story Time can open your
    # PDFs there in Zathura and play videos in mpv, from the laptop's
    # /srv/kid-library/books and /videos folders. null = off.
    # MagicDNS name and port of the laptop's kid-remote service. Copy its
    # token here once (README, "On her laptop").
    laptop = {
      url = "http://kidbook:7655";
      tokenFile = "/var/lib/storybook/laptop-token";
    };

    # Words per page. Short pages suit a five-year-old: one picture for
    # every few sentences.
    wordsPerPage = 60;

    images = {
      # Where pictures are painted, when you run `storybook paint`:
      #   "local"  FLUX.2 [klein] 4B (Apache 2.0) with stable-diffusion.cpp on
      #            one card. The LLM engine is stopped while it paints (both
      #            cards are full with the LLM) and started again after, so
      #            the tutor is off for those few minutes. Weights (~9 GB)
      #            download into llm.modelDir/storybook on first use.
      #   "cloud"  any OpenAI-style /v1/images/generations API (below). Only
      #            the picture descriptions are sent; the tutor stays up.
      backend = "local";

      # Picture size, width x height (landscape fits the laptop screen).
      size = "1024x768";

      # Painting style, put in front of every picture description.
      style = "A gentle children's picture-book illustration in soft watercolour and coloured pencil, warm pastel colours, friendly rounded characters with kind faces, cosy and calm, bright daylight, plenty of white space, no text or letters.";

      local = {
        # nvidia-smi index of the card to paint on. 1 = RTX 5070 (x16 slot:
        # loads the weights fastest).
        gpu = 1;
        steps = 4; # FLUX.2 [klein] is distilled for 4 steps
      };

      cloud = {
        # OpenAI-compatible endpoint and model, e.g. OpenAI:
        #   baseUrl = "https://api.openai.com/v1"; model = "gpt-image-1.5";
        # (check the provider's current model names and sizes; OpenAI's
        # landscape size is "1536x1024", set it in `size` above).
        baseUrl = "https://api.openai.com/v1";
        model = "CHANGE-ME";
        # The API key, one line, kept on the box and never in this repo:
        #   sudo install -m 600 /dev/stdin /var/lib/storybook/image-api-key
        keyFile = "/var/lib/storybook/image-api-key";
      };
    };
  };

  # Maths Time (modules/maths, README "Maths Time"): a maths game next to the
  # tutor. Counting, adding, take away, what comes next, which has more,
  # shapes and patterns, with pictures and spoken questions. Every question
  # and answer is made and checked by code, not by the LLM.
  maths = {
    enable = true;

    # Name shown in the tutor's sidebar and model picker.
    name = "Maths Time";

    # Where every activity starts: 1 = numbers to 5, 2 = to 10, 3 = to 20.
    # It moves up after 4 right first time in a row and down after 2 misses,
    # but only within one chat: a new chat starts here again.
    startLevel = 1;
  };
  
  # Diary (modules/journal, README "Diary"): "My Diary" next to the tutor.
  # She tells it about her day by talking; it writes her words down under
  # today's date, asks one question to help her remember more, and reads a
  # day back as a short diary page in her own voice ("read my diary", "what
  # did I do yesterday?"). Kept on this box only. You can read every day with
  # the `diary` command, and the diary tells her so if she asks.
  journal = {
    enable = true;

    # Name shown in the tutor's sidebar and model picker.
    name = "My Diary";

    # How far back she can ask about ("when did I go to the beach?").
    daysBack = 31;

    # Starter buttons on the empty diary screen.
    suggestions = [
      "Today I..."
      "Read my diary"
      "What did I do yesterday?"
    ];
  };

  # Clock & Calendar for her (modules/clock-calendar): a live analog clock,
  # today's calendar page, and lessons with games for reading both, spoken
  # in the tutor's voice. The lessons' answers are worked out and checked by
  # code, not the language model. Served at <tutor address>/clock/; on
  # kidbook, tapping the time on her top bar opens it. Needs tutor.enable.
  clockCalendar = {
    enable = true;

    # Seasons: "south" (December is summer) or "north".
    hemisphere = "south";

    # First column of the calendar: "monday" or "sunday".
    weekStartsOn = "monday";

    # Special days shown on the calendar, with a countdown in sleeps.
    # Birthdays go in /var/lib/clock-calendar/events.json on llama instead
    # (this repo is public); see README "Clock & Calendar".
    events = [
      { month = 1; day = 1; name = "New Year's Day"; emoji = "🎆"; }
      { month = 12; day = 25; name = "Christmas Day"; emoji = "🎄"; }
    ];
  };

  # Weekly note for you (modules/learning-note, README "Weekly note"): what
  # she asked about, read and practised, and anything worth a chat, from
  # every activity above. Counts and quotes come from code; the local model
  # only words a short opening and sorts her questions into topics. Read it
  # in the tutor (the "Weekly Note" model, admin accounts only) or with
  # `learning-note` on this box. Kept on this box only.
  learningNote = {
    enable = true;

    # Name of the admin-only model in the tutor.
    name = "Weekly Note";

    # When this week's note is made (systemd calendar time). It is made
    # again early on Monday, so Sunday evening is in it too.
    when = "Sun 18:00";

    # Use after bedtime (or before 5 am) is pointed out in the note:
    # "weekday time, weekend time". Keep it the same as kidbook's screensOff.
    bedtime = "18:30,19:00";
  };

  # OpenCode 2 (modules/opencode.nix, README "OpenCode"): an always-on agent
  # server running as the user, wired to the local model, for the OpenCode
  # iPhone/iPad app (and the `opencode` command here). Pair a phone with
  # `opencode-pair` and scan the QR code in the app.
  opencode = {
    enable = true;

    # Local server port, on 127.0.0.1 only (OpenCode's own default).
    port = 49374;

    # HTTPS port on https://<hostName>.<tailnet>.ts.net, your Tailscale
    # devices only; the phone connects here. null = localhost only (pair
    # over `ssh -L` instead). Not 443, 8443 or 10000 (Funnel's ports).
    httpsPort = 4096;

    # Folder the server starts in (null = the user's home); the app can
    # open other projects.
    directory = null;

    # Merged into /etc/opencode/opencode.json, e.g. MCP servers or agents
    # (https://opencode.ai/docs/config). The system file wins over
    # ~/.config/opencode/opencode.json, so put overrides here.
    extraConfig = { };
  };

  # SATA SSDs shown as dots in the Xmobar storage widget, in this order.
  # `id` is the start of the drive's name in /dev/disk/by-id after "ata-"
  # (check with: ls /dev/disk/by-id/ | grep -v part), so the order doesn't
  # depend on sdX letters, which change between boots.
  sataDrives = [
    { name = "840"; id = "Samsung_SSD_840_"; }   # 250 GB
    { name = "850"; id = "Samsung_SSD_850_"; }   # EVO 500 GB
    { name = "860"; id = "Samsung_SSD_860_"; }   # EVO 500 GB
    { name = "870"; id = "Samsung_SSD_870_"; }   # QVO 1 TB, also holds the OS
  ];

  # Weather in Xmobar, from the Bureau of Meteorology's anonymous FTP feeds
  # (ftp.bom.gov.au/anon/gen/fwo/), the files BOM publishes for scripts. Its
  # JSON app API now refuses scripts, so it isn't used. null = no weather.
  weather = {
    # Current temperature and rain since 9 am come from this station's
    # observations: Canberra Airport, WMO 94926. Other ACT stations are in
    # the same file, e.g. 94925 Tuggeranong.
    station = "94926";
    # Today's min/max, chance of rain and icon come from this forecast area.
    # Its AAC code, or its name exactly as BOM writes it ("Canberra"). List
    # them with:
    #   curl -s ftp://ftp.bom.gov.au/anon/gen/fwo/IDN11060.xml | grep -o 'aac="[^"]*" description="[^"]*"'
    forecastArea = "ACT_PT001";
    # BOM product files: NSW/ACT observations, NSW/ACT précis forecasts, and
    # the ACT warnings feed (warnings are territory-wide, not per suburb).
    observations = "IDN60920";
    forecasts = "IDN11060";
    warnings = "IDZ00061.warnings_act";
    # Clicking the weather opens this page.
    url = "https://www.bom.gov.au/places/act/canberra/forecast/";
  };

  remote = {
    # How llama-server (API + chat UI) is reachable beyond the LAN, via Tailscale:
    #   "funnel"  - public HTTPS at https://<hostName>.<tailnet>.ts.net,
    #               reachable by anyone; the API key below is the gate
    #   "tailnet" - same HTTPS URL, but only your own Tailscale devices
    #   null      - Tailscale runs, nothing is exposed through it
    expose = "funnel";

    # API keys for llama-server, one per line, kept on the machine and NEVER in
    # this repo. If the file is missing, a random key is generated at boot.
    # Read it with: sudo cat /var/lib/llama-secrets/api-keys
    # The key is required on the LAN port too. null = no key (tailnet/LAN only).
    apiKeyFile = "/var/lib/llama-secrets/api-keys";

    # Grafana monitoring dashboard, via Tailscale on port 8443:
    #   https://<hostName>.<tailnet>.ts.net:8443  ("funnel" | "tailnet" | null)
    # Protected by Grafana's own login (user admin; password generated on the
    # machine: sudo cat /var/lib/grafana-secrets/admin-password).
    # Also on the LAN at http://<hostName>:3000.
    dashboard = "funnel";
  };
}
