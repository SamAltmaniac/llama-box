# The XMonad desktop and coding-agent CLIs shared by llama and the laptop.
# They live in their own repo, https://github.com/SamAltmaniac/desktop-config
# (flake input `desktop-config`); this file only passes it this host's
# settings.
{ inputs, lib, settings, ... }:
let
  engine = import ../engine.nix { inherit lib settings; };
in
{
  imports = [ inputs.desktop-config.nixosModules.default ];

  desktop = {
    user = settings.user.name;
    sataDrives = settings.sataDrives or [ ];
    weather = settings.weather or null;
  } // lib.optionalAttrs (settings ? basalt) {
    # The bar's llm dot: green while Basalt answers /health. The laptop has no
    # `basalt` settings; its own `desktop.remoteLlm` points at llama instead.
    remoteLlm = { name = "basalt :${toString engine.port}"; url = "http://127.0.0.1:${toString engine.port}"; };
  } // (settings.desktop or { }); # laptop, dpi, remoteLlm
}
