# kid-backup on her laptop: her whole home folder (caches aside) goes to
# llama every hour, whenever it's reachable. Join once (README, "Backups").
{ config, lib, settings, ... }:
let
  b = settings.backup or { enable = false; };
  home = "/home/${settings.kid.name}";
in
{
  imports = [ ./default.nix ];

  services.kid-backup = lib.mkIf b.enable {
    enable = true;
    role = "laptop";
    parent = settings.parent.name;
    server.name = b.server or "llama";
    # Everything she makes lands somewhere in here, whichever app made it
    # (Sketch, Tux Paint, GCompris, and new apps later).
    paths = [ home ];
    exclude = [
      "${home}/.cache"
      "${home}/.local/share/Trash"
      "${home}/.mozilla/firefox/*/cache2"
      "${home}/.mozilla/firefox/*/storage/temporary"
      "${home}/.mozilla/firefox/*/crashes"
      "${home}/.mozilla/firefox/*/datareporting"
      "${home}/.xsession-errors*"
      "${home}/.local/share/recently-used.xbel"
      "*.lock"
      "*.tmp"
    ];
    named = import ./names.nix home;
    staleHours."*" = b.staleHours or 72;
  };
}
