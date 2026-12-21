# Tailscale, plus exposing services over HTTPS on this node's ts.net name:
#   llama-server (API + chat UI)  https://<host>.<tailnet>.ts.net        (port 443)
#   Grafana dashboard             https://<host>.<tailnet>.ts.net:8443
#   Tutor (Open WebUI)            https://<host>.<tailnet>.ts.net:<tutor.httpsPort>
#   Story Time pictures           the same, under /stories/ (modules/stories)
#   Clock & Calendar              the same, under /clock/ (modules/clock-calendar)
#   Basalt page with speech       https://<host>.<tailnet>.ts.net:<basalt.speech.httpsPort>
#                                 (its speech service under /speech/; modules/basalt)
# llama-server and Grafana are each "funnel" (public internet), "tailnet"
# (your Tailscale devices only) or null, via settings.remote.expose /
# settings.remote.dashboard. The tutor and Basalt's speech page are always
# tailnet-only.
#
# One-time manual step after the first switch:  sudo tailscale up
# (prints a login URL). For Funnel, also allow it for this node in the
# Tailscale admin console; the unit's log prints the link if needed.
{ config, lib, pkgs, settings, ... }:
let
  r = settings.remote;
  ts = "${config.services.tailscale.package}/bin/tailscale";

  # mode: "funnel" | "tailnet"; Funnel only allows ports 443, 8443 and 10000.
  publish = mode: httpsPort: target: ''
    echo "Publishing ${target} on :${toString httpsPort} (${mode})"
    timeout 60 ${ts} ${if mode == "funnel" then "funnel" else "serve"} \
      --bg --yes --https=${toString httpsPort} ${target} </dev/null || rc=1
  '';

  tutor = settings.tutor or { enable = false; };
  stories = settings.stories or { enable = false; };
  clock = settings.clockCalendar or { enable = false; };
  basalt = settings.basalt or { enable = false; };
  basaltSpeech = basalt.enable && ((basalt.speech or { }).enable or false);

  anything = r.expose != null || r.dashboard != null || tutor.enable || basaltSpeech;

  exposeScript = pkgs.writeShellScript "llama-tailscale-expose" ''
    set -u
    rc=0
    # Wait for tailscaled to be logged in (it isn't until `tailscale up`).
    for _ in $(seq 1 30); do
      state=$(${ts} status --json 2>/dev/null | ${pkgs.jq}/bin/jq -r .BackendState)
      [ "$state" = "Running" ] && break
      sleep 2
    done
    if [ "''${state:-}" != "Running" ]; then
      echo "Tailscale is not logged in (state: ''${state:-unknown})."
      echo "Run: sudo tailscale up   then: sudo systemctl restart llama-tailscale-expose"
      exit 0
    fi

    # Start from a clean slate so the config always matches settings.nix.
    ${ts} serve reset

    ${lib.optionalString (r.expose != null) (publish r.expose 443 (toString settings.llm.port))}
    ${lib.optionalString (r.dashboard != null) (publish r.dashboard 8443 "3000")}
    ${lib.optionalString tutor.enable
      (publish "tailnet" tutor.httpsPort (toString config.services.open-webui.port))}
    ${lib.optionalString (tutor.enable && stories.enable) ''
      # Story Time's pictures (approved books only), on the tutor's address.
      echo "Publishing /var/lib/storybook/public at :${toString tutor.httpsPort}/stories (tailnet)"
      timeout 60 ${ts} serve --bg --yes --https=${toString tutor.httpsPort} \
        --set-path /stories /var/lib/storybook/public </dev/null || rc=1
    ''}
    ${lib.optionalString (tutor.enable && clock.enable) ''
      # Clock & Calendar lessons, on the tutor's address (modules/clock-calendar).
      echo "Publishing Clock & Calendar at :${toString tutor.httpsPort}/clock (tailnet)"
      timeout 60 ${ts} serve --bg --yes --https=${toString tutor.httpsPort} \
        --set-path /clock http://127.0.0.1:${toString config.services.clock-calendar.port} </dev/null || rc=1
    ''}
    ${lib.optionalString basaltSpeech ''
      # Basalt's page over HTTPS (the microphone needs it), with its speech
      # service under /speech on the same address (modules/basalt).
      ${publish "tailnet" basalt.speech.httpsPort (toString basalt.port)}
      echo "Publishing Basalt speech at :${toString basalt.speech.httpsPort}/speech (tailnet)"
      timeout 60 ${ts} serve --bg --yes --https=${toString basalt.speech.httpsPort} \
        --set-path /speech http://127.0.0.1:${config.systemd.services.basalt-speech.environment.SPEECH_PORT} </dev/null || rc=1
    ''}

    ${ts} serve status
    exit $rc
  '';
in
{
  assertions = [
    {
      assertion = builtins.elem r.expose [ null "funnel" "tailnet" ]
        && builtins.elem r.dashboard [ null "funnel" "tailnet" ];
      message = "settings.remote.expose / .dashboard must be \"funnel\", \"tailnet\" or null";
    }
    {
      assertion = r.expose != "funnel" || r.apiKeyFile != null;
      message = "settings.remote.expose = \"funnel\" puts llama-server on the public internet; set settings.remote.apiKeyFile.";
    }
  ];

  services.tailscale = {
    enable = true;
    openFirewall = true; # WireGuard UDP port, for direct connections
  };

  systemd.services.llama-tailscale-expose = lib.mkIf anything {
    description = "Expose llama-server / Grafana / tutor via Tailscale";
    wantedBy = [ "multi-user.target" ];
    wants = [ "tailscaled.service" "network-online.target" ];
    after = [ "tailscaled.service" "network-online.target" ];
    # Re-run on rebuilds whenever what's exposed changes.
    restartTriggers = [ exposeScript ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = exposeScript;
    };
  };

  # With nothing exposed, clear any leftover serve/funnel config.
  systemd.services.llama-tailscale-unexpose = lib.mkIf (!anything) {
    description = "Remove any Tailscale serve/funnel config";
    wantedBy = [ "multi-user.target" ];
    after = [ "tailscaled.service" ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = "-${ts} serve reset";
    };
  };
}
