# The XMonad desktop and coding-agent CLIs shared by llama and the laptop.
# They live in their own repo, https://github.com/SamAltmaniac/desktop-config
# (flake input `desktop-config`); this file only passes it this host's
# settings.
{ inputs, lib, settings, ... }:
let
  # The laptop has no `llm` settings: it shows llama's engine instead.
  engine = import ../engine.nix { inherit lib settings; };
  hasLlm = settings ? llm;
in
{
  imports = [ inputs.desktop-config.nixosModules.default ];

  desktop = {
    user = settings.user.name;
    # The bar's llm dot. desktop.llm.port only knows the llama-server unit, so
    # Basalt is shown through remoteLlm, which polls /health at any URL.
    llm.port = if hasLlm && !engine.isBasalt then engine.port else null;
    sataDrives = settings.sataDrives or [ ];
    weather = settings.weather or null;
  } // lib.optionalAttrs (hasLlm && engine.isBasalt) {
    remoteLlm = { name = "basalt :${toString engine.port}"; url = "http://127.0.0.1:${toString engine.port}"; };
  } // (settings.desktop or { }); # laptop, dpi, remoteLlm
}
