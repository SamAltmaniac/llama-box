# Tailscale, plus exposing llama-server (API + chat UI) over HTTPS:
#   expose = "funnel"  -> public at https://<host>.<tailnet>.ts.net (API key required)
#   expose = "tailnet" -> same URL, only reachable from your Tailscale devices
#
# One-time manual step after the first switch:  sudo tailscale up
# (prints a login URL). For Funnel, also allow it for this node in the
# Tailscale admin console; the serve unit's log prints the link if needed.
{ config, lib, pkgs, settings, ... }:
let
  r = settings.remote;
  port = toString settings.llm.port;
  ts = "${config.services.tailscale.package}/bin/tailscale";

  exposeScript = pkgs.writeShellScript "llama-tailscale-expose" ''
    set -u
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

    ${if r.expose == "funnel" then ''
      timeout 60 ${ts} funnel --bg --yes ${port} </dev/null
    '' else ''
      timeout 60 ${ts} serve --bg --yes ${port} </dev/null
    ''}
    rc=$?
    ${ts} serve status
    exit $rc
  '';
in
{
  assertions = [
    {
      assertion = builtins.elem r.expose [ null "funnel" "tailnet" ];
      message = "settings.remote.expose must be \"funnel\", \"tailnet\" or null";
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

  systemd.services.llama-tailscale-expose = lib.mkIf (r.expose != null) {
    description = "Expose llama-server via Tailscale (${r.expose})";
    wantedBy = [ "multi-user.target" ];
    wants = [ "tailscaled.service" "network-online.target" ];
    after = [ "tailscaled.service" "network-online.target" ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = exposeScript;
    };
  };

  # Rebuilds rerun it when the mode changes; turning it off clears it.
  systemd.services.llama-tailscale-unexpose = lib.mkIf (r.expose == null) {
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
