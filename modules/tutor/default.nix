# Learning buddy for a child: Open WebUI in front of the local LLM, with a
# locked "tutor" preset, spoken answers and speech input, all on this box.
#
#   Open WebUI    127.0.0.1:8090, published tailnet-only over HTTPS on
#                 settings.tutor.httpsPort by modules/remote-access.nix
#                 (browsers only allow the microphone over HTTPS)
#   Kokoro TTS    127.0.0.1:8880, CPU, OpenAI-style /v1/audio/speech
#   Whisper STT   inside Open WebUI (faster-whisper, CPU, int8)
#
# The preset (system prompt, voice, starter questions) is written into Open
# WebUI's database before every start by sync-preset.py; its text is
# system-prompt.txt. The child's name is not in this public repo: the prompt
# uses {{USER_NAME}}, the name on her Open WebUI account. See README, "Tutor".
{ config, lib, pkgs, settings, ... }:
let
  t = settings.tutor;
  llm = settings.llm;
  engine = import ../engine.nix { inherit lib settings; };
  basalt = settings.basalt or { enable = false; };

  # Model sources: llama-server, plus Basalt when it is on. The tutor runs on
  # the default engine's model (modules/engine.nix). The other models have no
  # entry in Open WebUI's database, and Open WebUI shows such models to admin
  # accounts only, so a child's account still only gets the tutor.
  # Only one engine runs at a time; the other source's models are simply
  # missing from the list until it is started.
  apiBases = [ "http://127.0.0.1:${toString llm.port}/v1" ]
    ++ lib.optional basalt.enable "http://127.0.0.1:${toString basalt.port}/v1";
  keyFile = settings.remote.apiKeyFile;

  webuiPort = 8090;
  ttsPort = 8880;
  secretsDir = "/var/lib/llama-tutor";
  envFile = "${secretsDir}/open-webui.env";

  # Open WebUI's own Python, so sync-preset.py can use its database layer.
  owui = config.services.open-webui.package;
  owuiPython = pkgs.python3.withPackages (ps: [ (ps.toPythonModule owui) ]);

  kokoroPython = pkgs.python3.withPackages (ps: [
    ps.kokoro
    ps.soundfile
    ps.spacy-models.en_core_web_sm # misaki's English G2P; it can't download it itself
  ]);

  preset = {
    id = "tutor";
    name = t.presetName;
    baseModel = engine.model;
    # The tutor's base model is hidden and carries her prompt. On Basalt that
    # is also the model you chat with yourself, so admins get a plain entry.
    plainChat = engine.isBasalt;
    description = "Answers questions with examples, and asks what to find out next.";
    voice = t.voice;
    # settings.tutor.thinking: reason before answering (slower, more
    # accurate); only the answer is shown as text and read aloud.
    params = {
      temperature = t.temperature;
      custom_params.chat_template_kwargs = { enable_thinking = t.thinking; };
    };
    suggestions = t.suggestions;
  };

  # Writes the env file Open WebUI starts with: keys that don't belong in the
  # Nix store or this repo.
  initEnv = pkgs.writeShellScript "open-webui-env" ''
    set -eu
    umask 077
    mkdir -p ${secretsDir}
    if [ ! -s ${secretsDir}/webui-secret-key ]; then
      ${pkgs.openssl}/bin/openssl rand -hex 32 > ${secretsDir}/webui-secret-key
    fi
    ${if keyFile != null then ''
      # First key in llama-server's key file (skipping comments).
      key=$(grep -v '^#' ${keyFile} | grep -m1 . || true)
    '' else ''
      key=none
    ''}
    {
      echo "WEBUI_SECRET_KEY=$(cat ${secretsDir}/webui-secret-key)"
      # One key per entry of OPENAI_API_BASE_URLS (Basalt uses the same key file).
      echo "OPENAI_API_KEYS=${lib.concatMapStringsSep ";" (_: "$key") apiBases}"
      # Read by the diary, Story Time and Maths Time, which talk to the default engine.
      echo "OPENAI_API_KEY=$key"
    } > ${envFile}.tmp
    mv ${envFile}.tmp ${envFile}
  '';

  b = v: if v then "True" else "False";
in
lib.mkIf t.enable {
  assertions = [{
    assertion = !(builtins.elem t.httpsPort [ 443 8443 10000 ]);
    message = "settings.tutor.httpsPort must not be 443, 8443 or 10000: those are the ports Tailscale Funnel can make public.";
  }];

  # ---------------------------------------------------------- Open WebUI
  services.open-webui = {
    enable = true;
    host = "127.0.0.1"; # reached through Tailscale HTTPS only
    port = webuiPort;
    environmentFile = envFile;
    environment = {
      SCARF_NO_ANALYTICS = "True";
      DO_NOT_TRACK = "True";
      ANONYMIZED_TELEMETRY = "False";

      # Settings come from here on every start; changes made in the admin
      # panel last until the next restart. Edit this file instead.
      ENABLE_PERSISTENT_CONFIG = "False";

      WEBUI_NAME = t.presetName;
      ENABLE_SIGNUP = "False"; # the first account (admin) can still sign up
      DEFAULT_USER_ROLE = "user";
      ENABLE_VERSION_UPDATE_CHECK = "False";
      ENABLE_COMMUNITY_SHARING = "False";
      ENABLE_MESSAGE_RATING = "False";
      ENABLE_EVALUATION_ARENA_MODELS = "False";

      # llama-server, and Basalt if enabled (keys come from the env file).
      # Basalt's models are admin-only; see apiBases above.
      ENABLE_OLLAMA_API = "False";
      OPENAI_API_BASE_URLS = lib.concatStringsSep ";" apiBases;
      # Open WebUI uses the list above; the diary, Story Time and Maths Time
      # read this one: the default engine.
      OPENAI_API_BASE_URL = "http://127.0.0.1:${toString engine.port}/v1";
      DEFAULT_MODELS = preset.id;

      # Background tasks run on the base model without the tutor's rules, so
      # only keep chat titles.
      ENABLE_FOLLOW_UP_GENERATION = "False";
      ENABLE_TAGS_GENERATION = "False";
      ENABLE_AUTOCOMPLETE_GENERATION = "False";

      # Nothing beyond chatting with the tutor.
      ENABLE_WEB_SEARCH = "False";
      ENABLE_IMAGE_GENERATION = "False";
      ENABLE_CODE_EXECUTION = "False";
      ENABLE_CODE_INTERPRETER = "False";
      ENABLE_MEMORIES = "False";
      ENABLE_NOTES = "False";
      ENABLE_CHANNELS = "False";
      RAG_EMBEDDING_MODEL = ""; # no document search: skips loading an embedding model

      # What a non-admin account may do: talk, listen, read old chats.
      USER_PERMISSIONS_CHAT_CONTROLS = b false; # the side panel with prompt/params
      USER_PERMISSIONS_CHAT_SYSTEM_PROMPT = b false;
      USER_PERMISSIONS_CHAT_PARAMS = b false;
      USER_PERMISSIONS_CHAT_VALVES = b false;
      USER_PERMISSIONS_CHAT_FILE_UPLOAD = b false;
      USER_PERMISSIONS_CHAT_WEB_UPLOAD = b false;
      USER_PERMISSIONS_CHAT_MULTIPLE_MODELS = b false;
      USER_PERMISSIONS_CHAT_TEMPORARY = b false; # every chat is kept, so a parent can read it
      USER_PERMISSIONS_CHAT_DELETE = b false;
      USER_PERMISSIONS_CHAT_DELETE_MESSAGE = b false;
      USER_PERMISSIONS_CHAT_SHARE = b false;
      USER_PERMISSIONS_CHAT_IMPORT = b false;
      USER_PERMISSIONS_CHAT_STT = b true;
      USER_PERMISSIONS_CHAT_TTS = b true;
      USER_PERMISSIONS_CHAT_CALL = b true;
      USER_PERMISSIONS_FEATURES_WEB_SEARCH = b false;
      USER_PERMISSIONS_FEATURES_IMAGE_GENERATION = b false;
      USER_PERMISSIONS_FEATURES_CODE_INTERPRETER = b false;
      USER_PERMISSIONS_FEATURES_NOTES = b false;
      USER_PERMISSIONS_FEATURES_CHANNELS = b false;
      USER_PERMISSIONS_FEATURES_MEMORIES = b false;
      USER_PERMISSIONS_FEATURES_SUBAGENTS = b false;
      USER_PERMISSIONS_FEATURES_CALENDAR = b false;
      USER_PERMISSIONS_FEATURES_API_KEYS = b false;

      # Speech in: Whisper on the CPU (model downloaded on first use).
      AUDIO_STT_ENGINE = "";
      WHISPER_MODEL = t.whisperModel;
      WHISPER_LANGUAGE = "en";

      # Speech out: Kokoro (below), split per sentence so speaking starts early.
      AUDIO_TTS_ENGINE = "openai";
      AUDIO_TTS_OPENAI_API_BASE_URL = "http://127.0.0.1:${toString ttsPort}/v1";
      AUDIO_TTS_OPENAI_API_KEY = "local";
      AUDIO_TTS_MODEL = "kokoro";
      AUDIO_TTS_VOICE = t.voice;
      AUDIO_TTS_SPLIT_ON = "punctuation";

      # Read by sync-preset.py.
      TUTOR_PROMPT_FILE = "${./system-prompt.txt}";
      TUTOR_PRESET = builtins.toJSON preset;
    };
  };

  systemd.services.open-webui-env = {
    description = "Keys for Open WebUI";
    after = lib.optional (keyFile != null) "llama-api-key-init.service";
    wants = lib.optional (keyFile != null) "llama-api-key-init.service";
    # Not RemainAfterExit: it runs again on every Open WebUI (re)start, so a
    # changed llama-server key is picked up by `systemctl restart open-webui`.
    serviceConfig = {
      Type = "oneshot";
      ExecStart = initEnv;
    };
  };

  systemd.services.open-webui = {
    wants = [ "open-webui-env.service" "kokoro-tts.service" ];
    after = [ "open-webui-env.service" ];
    path = [ pkgs.ffmpeg-headless ]; # pydub converts recorded audio with it
    restartTriggers = [ ./system-prompt.txt ./sync-preset.py ];
    serviceConfig = {
      # "-": a failed sync must never keep the web UI down.
      ExecStartPre = [ "-${owuiPython}/bin/python ${./sync-preset.py}" ];
      CPUWeight = 50; # Whisper shares the CPU with the experts the LLM keeps in RAM
    };
  };

  # ----------------------------------------------------------- Kokoro TTS
  systemd.services.kokoro-tts = {
    description = "Kokoro text-to-speech (CPU) for Open WebUI";
    wantedBy = [ "multi-user.target" ];
    wants = [ "network-online.target" ];
    after = [ "network-online.target" ];
    environment = {
      KOKORO_HOST = "127.0.0.1";
      KOKORO_PORT = toString ttsPort;
      KOKORO_VOICE = t.voice;
      KOKORO_SPEED = toString t.speed;
      KOKORO_THREADS = "4";
      HF_HOME = "/var/lib/kokoro-tts/hf";
      HOME = "/var/lib/kokoro-tts";
    };
    serviceConfig = {
      ExecStart = "${kokoroPython}/bin/python ${./kokoro-server.py}";
      DynamicUser = true;
      StateDirectory = "kokoro-tts";
      WorkingDirectory = "/var/lib/kokoro-tts";
      Restart = "on-failure";
      RestartSec = 30;
      TimeoutStartSec = "15min"; # first start downloads the model
      CPUWeight = 50;
      Nice = 5;
      PrivateTmp = true;
      ProtectHome = true;
      NoNewPrivileges = true;
    };
  };
}
