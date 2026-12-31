# OpenCode 2 (https://opencode.ai) as an always-on agent server on this box,
# wired to the local model, for the OpenCode iPhone/iPad app.
#
#   - `opencode` (OpenCode 2, numtide's `opencode2` package) for the user.
#   - systemd `opencode`: `opencode serve --service` as the user, on
#     127.0.0.1 only. It is the user's "background service", so the
#     terminal `opencode` and `opencode pair` find and share it.
#   - /etc/opencode/opencode.json (system config, overrides the user's):
#     providers for llama-server and, if enabled, Basalt, with the API key
#     read from a user-readable copy; default model = whichever engine
#     starts at boot.
#   - Tailscale HTTPS on https://<host>.<tailnet>.ts.net:<httpsPort>, your
#     Tailscale devices only, which is what the phone connects to.
#   - `opencode-pair`: prints the one-time link + QR code for the app,
#     pointing at that HTTPS address.
#
# Settings: settings.opencode. README: "OpenCode (agent from your phone)".
{ config, lib, pkgs, inputs, settings, ... }:
let
  oc = settings.opencode or { enable = false; };
  user = settings.user.name;
  home = "/home/${user}";
  llm = settings.llm;
  basalt = settings.basalt or { enable = false; };
  keyFile = settings.remote.apiKeyFile;

  # The same llm-agents (and binary cache) that desktop-config gets goose and
  # crush from.
  agentPkgs = inputs.desktop-config.inputs.llm-agents.packages.${pkgs.stdenv.hostPlatform.system};
  opencode2 = agentPkgs.opencode2;

  # Upstream's binary is `opencode`; numtide installs it as `opencode2` so it
  # can sit next to OpenCode 1. Give it its own name back (OpenCode 1 is not
  # installed here; see the assertion below).
  opencode = pkgs.runCommand "opencode-${opencode2.version}" { } ''
    mkdir -p $out/bin
    ln -s ${lib.getExe opencode2} $out/bin/opencode
    ln -s ${lib.getExe opencode2} $out/bin/opencode2
  '';
  ocBin = "${opencode}/bin/opencode";

  ts = "${config.services.tailscale.package}/bin/tailscale";
  jq = "${pkgs.jq}/bin/jq";

  # Where the API key is copied for the user (llama-secrets is root-only).
  llmKey = "/var/lib/opencode/llm-key";

  # Output cap per reply: a quarter of the context, at most 32k.
  limits = context: { inherit context; output = lib.min 32768 (context / 4); };

  provider = name: port: models: {
    inherit name;
    package = "@opencode/ai/providers/openai-compatible";
    settings = {
      baseURL = "http://127.0.0.1:${toString port}/v1";
    } // lib.optionalAttrs (keyFile != null) {
      apiKey = "{file:${llmKey}}";
    };
    inherit models;
  };

  m = llm.models.${llm.model};
  basaltOn = basalt.enable or false;

  ocConfig = {
    "$schema" = "https://opencode.ai/config.json";
    # Default model for new sessions; pick the other one per session in the
    # app or TUI. Only one engine runs at a time (see README "Basalt").
    model =
      if basaltOn && (basalt.autostart or false)
      then "basalt/${(lib.head basalt.models).alias}" # the pack Basalt loads first
      else "llama/${llm.model}";
    providers = {
      llama = provider "llama-server (this box)" llm.port {
        ${llm.model} = {
          name = "${llm.model} (llama.cpp)";
          limit = limits m.context;
        };
      };
    } // lib.optionalAttrs basaltOn {
      # Every pack in settings.basalt.models; asking for one makes Basalt
      # swap to it (one loaded at a time).
      basalt = provider "Basalt (this box)" basalt.port (lib.listToAttrs (map (bm: {
        name = bm.alias;
        value = {
          name = "${bm.alias} (Basalt)";
          limit = limits (bm.settings.max-context or 65536);
        };
      }) basalt.models));
    };
  } // (oc.extraConfig or { });

  # Copies the first key line of llama-server's key file (the key Basalt
  # also uses) to a file only the user can read.
  keyCopy = pkgs.writeShellScript "opencode-llm-key" ''
    set -eu
    umask 077
    mkdir -p ${dirOf llmKey}
    grep -v '^[[:space:]]*#' ${keyFile} | grep -m1 . | tr -d '\n' > ${llmKey}.tmp
    chown ${user}:users ${llmKey}.tmp
    chmod 400 ${llmKey}.tmp
    mv -f ${llmKey}.tmp ${llmKey}
  '';

  waitForTailscale = ''
    for _ in $(seq 1 30); do
      state=$(${ts} status --json 2>/dev/null | ${jq} -r .BackendState)
      [ "$state" = "Running" ] && break
      sleep 2
    done
  '';

  publish = pkgs.writeShellScript "opencode-tailscale-serve" ''
    set -u
    ${waitForTailscale}
    if [ "''${state:-}" != "Running" ]; then
      echo "Tailscale is not logged in (state: ''${state:-unknown}); run: sudo tailscale up"
      exit 0
    fi
    echo "Publishing OpenCode on :${toString oc.httpsPort} (tailnet)"
    timeout 60 ${ts} serve --bg --yes --https=${toString oc.httpsPort} \
      http://127.0.0.1:${toString oc.port} </dev/null
  '';

  unpublish = pkgs.writeShellScript "opencode-tailscale-unserve" ''
    ${ts} serve --https=${toString oc.httpsPort} off </dev/null || true
  '';

  # `opencode pair` with the Tailscale HTTPS address in the link, so the QR
  # code works from the phone. Extra arguments go to `opencode pair`.
  pairCmd = pkgs.writeShellScriptBin "opencode-pair" ''
    set -eu
    ${if oc.httpsPort == null then ''
      exec ${ocBin} pair "$@"
    '' else ''
      name=$(${ts} status --json 2>/dev/null | ${jq} -r '.Self.DNSName // empty' | sed 's/\.$//')
      if [ -z "$name" ]; then
        echo "Tailscale isn't up (run: sudo tailscale up). Printing a localhost link instead." >&2
        exec ${ocBin} pair "$@"
      fi
      exec ${ocBin} pair --url "https://$name:${toString oc.httpsPort}" "$@"
    ''}
  '';
in
lib.mkIf oc.enable {
  assertions = [
    {
      assertion = !(builtins.elem "opencode" config.desktop.agents);
      message = "settings.opencode installs OpenCode 2 as `opencode`; remove \"opencode\" (OpenCode 1) from desktop.agents.";
    }
    {
      assertion = oc.httpsPort == null || !(builtins.elem oc.httpsPort [ 443 8443 10000 ]);
      message = "settings.opencode.httpsPort: 443, 8443 and 10000 are Funnel's (public) ports; pick another.";
    }
  ];

  environment.systemPackages = [ opencode pairCmd ];

  environment.etc."opencode/opencode.json".text = builtins.toJSON ocConfig;

  systemd.services.opencode-llm-key = lib.mkIf (keyFile != null) {
    description = "Copy the llama-server API key for OpenCode";
    wantedBy = [ "multi-user.target" ];
    requires = [ "llama-api-key-init.service" ];
    after = [ "llama-api-key-init.service" ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = keyCopy;
    };
  };

  systemd.services.opencode = {
    description = "OpenCode server (agent for the OpenCode app and terminal)";
    wantedBy = [ "multi-user.target" ];
    wants = [ "network-online.target" ] ++ lib.optional (keyFile != null) "opencode-llm-key.service";
    after = [ "network-online.target" ] ++ lib.optional (keyFile != null) "opencode-llm-key.service";
    restartTriggers = [ config.environment.etc."opencode/opencode.json".source ];
    environment = {
      HOME = home;
      # The agent runs commands as the user, with the user's tools.
      PATH = lib.mkForce (lib.concatStringsSep ":" [
        "/run/wrappers/bin"
        "${home}/.nix-profile/bin"
        "/etc/profiles/per-user/${user}/bin"
        "/run/current-system/sw/bin"
      ]);
    };
    serviceConfig = {
      User = user;
      Group = "users";
      WorkingDirectory = if (oc.directory or null) == null then home else oc.directory;
      # --service: registers as the user's background service (state in
      # ~/.local/state/opencode), so `opencode` and `opencode pair` use it.
      # Its password is generated once and kept in
      # ~/.config/opencode/service.json.
      ExecStart = lib.escapeShellArgs [
        ocBin "serve" "--service"
        "--hostname" "127.0.0.1"
        "--port" (toString oc.port)
      ];
      Restart = "always";
      RestartSec = 5;
    };
  };

  # Its own unit rather than a line in remote-access.nix's script. That
  # script runs `tailscale serve reset` whenever it re-runs, so this one is
  # PartOf it: restarted (and so re-published) right after it.
  systemd.services.opencode-tailscale-serve = lib.mkIf (oc.httpsPort != null) {
    description = "Expose OpenCode on Tailscale HTTPS (tailnet only)";
    wantedBy = [ "multi-user.target" ];
    wants = [ "tailscaled.service" "network-online.target" ];
    after = [
      "tailscaled.service" "network-online.target"
      "llama-tailscale-expose.service" "llama-tailscale-unexpose.service"
    ];
    partOf = [ "llama-tailscale-expose.service" ];
    restartTriggers = [ publish ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = publish;
      ExecStop = unpublish;
    };
  };
}
