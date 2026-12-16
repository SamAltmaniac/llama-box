# kid-remote: lets Story Time on llama open PDF books in Zathura and play
# videos in mpv on the child's laptop (README, "Story time" -> "On her laptop").
#
# A user service in the child's desktop session, listening on
# services.kid-remote.port. Only reachable over Tailscale on a laptop whose
# firewall trusts tailscale0 (kidbook's does), and every request needs the
# token in /var/lib/kid-remote/token (made on first start). It can only open
# files in the library folders the parent fills:
#   <libraryDir>/books/*.pdf   <libraryDir>/videos/*
# and, for Show and Tell (modules/show-and-tell on llama), read her Sketch
# pages in ~/Pictures/Sketchbook (read-only: it sends llama a JPEG copy).
#
# On kidbook: import this module and set services.kid-remote.enable = true.
{ config, lib, pkgs, ... }:
let
  cfg = config.services.kid-remote;
  python = pkgs.python3.withPackages (ps: [ ps.pymupdf ]);
  tokenDir = "/var/lib/kid-remote";
in
{
  options.services.kid-remote = {
    enable = lib.mkEnableOption "Story Time remote control of Zathura and mpv";
    user = lib.mkOption {
      type = lib.types.str;
      description = "The child's account: the service runs in its desktop session.";
    };
    parent = lib.mkOption {
      type = lib.types.str;
      description = "The parent's account: owns the library folders.";
    };
    libraryDir = lib.mkOption {
      type = lib.types.str;
      default = "/srv/kid-library";
      description = "Holds books/ (PDFs) and videos/, writable by the parent only.";
    };
    port = lib.mkOption {
      type = lib.types.port;
      default = 7655;
    };
  };

  config = lib.mkIf cfg.enable {
    environment.systemPackages = [ pkgs.zathura pkgs.mpv ];

    systemd.tmpfiles.rules = [
      "d ${cfg.libraryDir} 0755 ${cfg.parent} users -"
      "d ${cfg.libraryDir}/books 0755 ${cfg.parent} users -"
      "d ${cfg.libraryDir}/videos 0755 ${cfg.parent} users -"
      "d ${tokenDir} 0700 ${cfg.user} users -"
    ];

    # The token llama sends; copied there once (README).
    systemd.services.kid-remote-token = {
      description = "Create the kid-remote token";
      wantedBy = [ "multi-user.target" ];
      after = [ "systemd-tmpfiles-setup.service" ];
      serviceConfig.Type = "oneshot";
      script = ''
        if [ ! -s ${tokenDir}/token ]; then
          umask 077
          ${pkgs.openssl}/bin/openssl rand -hex 32 > ${tokenDir}/token
        fi
        chown ${cfg.user}:users ${tokenDir} ${tokenDir}/token
        chmod 600 ${tokenDir}/token
      '';
    };

    systemd.user.services.kid-remote = {
      description = "Story Time remote: books in Zathura, videos in mpv";
      wantedBy = [ "graphical-session.target" ];
      partOf = [ "graphical-session.target" ];
      after = [ "graphical-session.target" ];
      unitConfig.ConditionUser = cfg.user;
      environment = {
        KID_REMOTE_LIBRARY = cfg.libraryDir;
        KID_REMOTE_TOKEN_FILE = "${tokenDir}/token";
        KID_REMOTE_PORT = toString cfg.port;
        KID_REMOTE_ZATHURA = "${pkgs.zathura}/bin/zathura";
        KID_REMOTE_MPV = "${pkgs.mpv}/bin/mpv";
        KID_REMOTE_TESSERACT = "${pkgs.tesseract}/bin/tesseract";
      };
      path = [ pkgs.systemd ]; # busctl
      serviceConfig = {
        ExecStart = "${python}/bin/python3 -I ${./kid-remote.py}";
        Restart = "on-failure";
        RestartSec = 5;
      };
    };

    # Port reachable over Tailscale only (kidbook trusts tailscale0; nothing
    # opens it on Wi-Fi).
  };
}
