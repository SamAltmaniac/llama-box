# The XMonad desktop and coding-agent CLIs shared by llama and the laptop.
# They live in their own repo, https://github.com/SamAltmaniac/desktop-config
# (flake input `desktop-config`); this file only passes it this host's
# settings.
{ inputs, settings, ... }:
{
  imports = [ inputs.desktop-config.nixosModules.default ];

  desktop = {
    user = settings.user.name;
    # Only llama runs llama-server itself; the laptop shows llama's.
    llm.port = settings.llm.port or null;
    sataDrives = settings.sataDrives or [ ];
    weather = settings.weather or null;
  } // (settings.desktop or { }); # laptop, dpi, remoteLlm
}
