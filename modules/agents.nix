# Coding-agent CLIs from numtide's llm-agents.nix flake
# (https://numtide.github.io/llm-agents.nix/ lists everything it packages).
# Which ones get installed is `agents` in settings.nix.
{ pkgs, inputs, settings, ... }:
let
  agentPkgs = inputs.llm-agents.packages.${pkgs.stdenv.hostPlatform.system};
in
{
  environment.systemPackages = map (name: agentPkgs.${name}) settings.agents;

  # Numtide's CI builds every package daily and pushes it here, so nothing
  # compiles on this box. Only hits because flake.nix does NOT make
  # llm-agents follow our nixpkgs.
  nix.settings = {
    extra-substituters = [ "https://cache.numtide.com" ];
    extra-trusted-public-keys = [
      "niks3.numtide.com-1:DTx8wZduET09hRmMtKdQDxNNthLQETkc/yaX7M4qK0g="
    ];
  };
}
