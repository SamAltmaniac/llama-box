# kid-backup: versioned, tested backups of the child's work (README, "Backups").
#
#   llama   (role "server")  restic REST server on the OS disk, append-only,
#           reachable only over Tailscale. Backs up its own kid state
#           (tutor chats, diary, Story Time books, calendar) every hour,
#           thins old snapshots daily, copies everything to the second
#           copies (cloud bucket and/or a USB disk), and once a week
#           restores the latest backups into a scratch folder and opens every
#           database, diary page and picture to prove they come back.
#   kidbook (role "laptop")  pushes her home folder (Sketch drawings, Tux
#           Paint, GCompris progress, ...) to llama every hour, whenever
#           llama is reachable. Joined once with `kid-backup join`.
#
# The work is done by restic; kid-backup.py decides what goes in, keeps the
# passwords on the machines (never in this public repo), and does restores.
#
# Adding a path: any module on the host can add to the lists, e.g.
#   services.kid-backup.paths = [ "/var/lib/turtle" ];
#   services.kid-backup.sqlite = [ "/var/lib/turtle/progress.db" ];   # copied safely while in use
#   services.kid-backup.named.turtle = [ "/var/lib/turtle" ];          # `kid-backup restore turtle`
# On kidbook her whole home folder is already included, caches aside.
{ config, lib, pkgs, utils, ... }:
let
  cfg = config.services.kid-backup;
  isServer = cfg.role == "server";
  stateDir = "/var/lib/kid-backup";
  serverDir = "${stateDir}/server";
  metricsDir = "${stateDir}/metrics";

  python = pkgs.python3; # stdlib only (sqlite3 included)

  kid-backup = pkgs.writeShellScriptBin "kid-backup" ''
    export PATH=${lib.makeBinPath [ pkgs.restic pkgs.util-linux pkgs.coreutils config.systemd.package ]}:$PATH
    exec ${python}/bin/python3 -I ${./kid-backup.py} "$@"
  '';

  copyType = lib.types.submodule {
    options = {
      name = lib.mkOption {
        type = lib.types.strMatching "[a-z0-9-]+";
        description = "Short name, e.g. cloud or usb.";
      };
      repository = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        description = ''
          Any restic repository location (b2:bucket:path, s3:..., sftp:...,
          rclone:..., or a local folder). One sub-repository per machine is
          made under it. null for a USB disk (usbLabel).
        '';
      };
      environmentFile = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        description = "File on llama with the copy's access keys (e.g. B2_ACCOUNT_ID=...). Never in this repo.";
      };
      usbLabel = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        description = "Filesystem label of a USB disk: copied to whenever it's plugged into llama, then unmounted.";
      };
      staleDays = lib.mkOption {
        type = lib.types.nullOr lib.types.int;
        default = null;
        description = "Warn when this copy is older than this (default 3 days; 31 for a USB disk).";
      };
    };
  };

  config-json = pkgs.writeText "kid-backup.json" (builtins.toJSON ({
    inherit (cfg) role host paths exclude sqlite named stopForRestore stateIgnore keep;
    inherit stateDir serverDir;
    cacheDir = "/var/cache/kid-backup";
    restic = "${pkgs.restic}/bin/restic";
    mkpasswd = "${pkgs.mkpasswd}/bin/mkpasswd";
    serverName = cfg.server.name;
    url = if isServer then "http://127.0.0.1:${toString cfg.server.port}"
          else "http://${cfg.server.name}:${toString cfg.server.port}";
    clients = if isServer then lib.unique ([ cfg.host ] ++ cfg.server.clients) else [ cfg.host ];
    namedByMachine = cfg.server.clientNamed // { ${cfg.host} = cfg.named; };
    joinDir = "${stateDir}/join";
    joinGroup = "wheel";     # the parent can read join files without root
    serverUser = "restic";   # the REST server's user and group
    parent = cfg.parent;
    copies = map (c: c // {
      staleDays = if c.staleDays != null then c.staleDays else if c.usbLabel != null then 31 else 3;
    }) cfg.copies;
    staleHours = cfg.staleHours;
    drillReadData = cfg.drillReadData;
    metricsDir = if cfg.metrics then metricsDir else null;
  }));

  usbCopies = lib.filter (c: c.usbLabel != null) cfg.copies;
  deviceUnit = label: "${utils.escapeSystemdPath "/dev/disk/by-label/${label}"}.device";

  jobDefaults = {
    path = [ kid-backup ];
    environment.KID_BACKUP_CONFIG = "/etc/kid-backup/config.json";
    serviceConfig = {
      Type = "oneshot";
      UMask = "0077";
      Nice = 10;
      IOSchedulingClass = "idle";
    };
  };
in
{
  options.services.kid-backup = {
    enable = lib.mkEnableOption "backups of the child's work";

    role = lib.mkOption {
      type = lib.types.enum [ "server" "laptop" ];
      description = "server = llama (keeps every machine's backups), laptop = pushes to it.";
    };

    host = lib.mkOption {
      type = lib.types.strMatching "[a-z0-9-]+";
      default = config.networking.hostName;
      description = "Name of this machine in the backups (and its login on the server).";
    };

    parent = lib.mkOption {
      type = lib.types.str;
      description = "The parent's account (used in the join instructions).";
    };

    paths = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      description = "Files and folders to back up. Missing ones are skipped (an app not used yet).";
    };

    exclude = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      description = "restic exclude patterns (caches, downloads that can be fetched again).";
    };

    sqlite = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      description = ''
        SQLite databases written while in use: each is copied with SQLite's
        online backup (consistent, integrity-checked) and that copy is backed
        up instead of the live file. Put it back with `kid-backup restore`.
      '';
    };

    named = lib.mkOption {
      type = lib.types.attrsOf (lib.types.listOf lib.types.str);
      default = { };
      description = "Friendly names for restores: `kid-backup restore drawings`.";
    };

    stopForRestore = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      description = "Services stopped during an in-place restore (they hold the databases).";
    };

    stateIgnore = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      description = ''
        Folders in /var/lib (or /var/lib/private) that `kid-backup status`
        should not list as "not backed up": caches, models, system state.
      '';
    };

    keep = lib.mkOption {
      type = lib.types.attrsOf lib.types.int;
      default = {
        hourly = 48;   # every hour for two days
        daily = 60;    # a version per day for two months
        weekly = 26;   # per week for half a year
        monthly = 36;  # per month for three years
        yearly = 50;   # per year, for as long as she grows up
      };
      description = "How many snapshots to keep (restic forget --keep-*). Snapshots tagged keep stay forever.";
    };

    staleHours = lib.mkOption {
      type = lib.types.attrsOf lib.types.int;
      default = { };
      description = "Warn when a machine's last backup is older than this many hours (\"*\" = default).";
    };

    copies = lib.mkOption {
      type = lib.types.listOf copyType;
      default = [ ];
      description = "Second copies of every machine's backups (server only).";
    };

    drillReadData = lib.mkOption {
      type = lib.types.str;
      default = "10%";
      description = "Share of the stored data read back and verified by each weekly drill.";
    };

    metrics = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = ''
        Write Prometheus metrics (kid_backup_ok, kid_backup_last_success_seconds)
        for the node exporter's textfile collector (modules/monitoring).
      '';
    };

    server = {
      name = lib.mkOption {
        type = lib.types.str;
        default = "llama";
        description = "The server's Tailscale (MagicDNS) name.";
      };
      port = lib.mkOption {
        type = lib.types.port;
        default = 8008;
        description = "restic REST server port, open on tailscale0 only.";
      };
      clients = lib.mkOption {
        type = lib.types.listOf (lib.types.strMatching "[a-z0-9-]+");
        default = [ ];
        description = "Other machines that back up here (server only).";
      };
      clientNamed = lib.mkOption {
        type = lib.types.attrsOf (lib.types.attrsOf (lib.types.listOf lib.types.str));
        default = { };
        description = "The other machines' restore names, so llama can restore their files by name too.";
      };
    };
  };

  config = lib.mkIf cfg.enable (lib.mkMerge [
    {
      assertions = [{
        assertion = lib.all (c: (c.repository == null) != (c.usbLabel == null)) cfg.copies;
        message = "services.kid-backup.copies: give each copy either a repository or a usbLabel.";
      }];

      environment.systemPackages = [ kid-backup pkgs.restic ];
      environment.etc."kid-backup/config.json".source = config-json;

      systemd.tmpfiles.rules = [
        "d ${stateDir} 0755 root root -"
        # status/: readable summaries (status, last runs) for other tools.
        "d ${stateDir}/status 0775 root ${if isServer then "restic" else "root"} -"
        "d ${stateDir}/restored 0700 root root -"
        "d /var/cache/kid-backup 0755 root root -"
        "d /var/cache/kid-backup/root 0700 root root -"
      ];

      # Every hour. A laptop that was asleep or away catches up when it's back
      # (Persistent), after a short wait for Wi-Fi and Tailscale.
      systemd.services.kid-backup = jobDefaults // {
        description = "Back up the child's work";
        wants = [ "network-online.target" ];
        after = [ "network-online.target" ] ++ lib.optionals isServer [ "kid-backup-setup.service" "restic-rest-server.socket" ];
        restartIfChanged = false;
        script = "kid-backup run --tag auto --wait ${if isServer then "60" else "180"}";
      };
      systemd.timers.kid-backup = {
        wantedBy = [ "timers.target" ];
        timerConfig = {
          OnCalendar = "hourly";
          OnBootSec = "10min";
          Persistent = true;
          RandomizedDelaySec = "5min";
        };
      };
    }

    (lib.mkIf isServer {
      services.restic.server = {
        enable = true;
        listenAddress = toString cfg.server.port;
        dataDir = serverDir;
        appendOnly = true;   # a client can add backups, never delete them
        privateRepos = true; # each machine sees only its own
      };

      # Tailscale only: not on the LAN.
      networking.firewall.interfaces.tailscale0.allowedTCPPorts = [ cfg.server.port ];

      systemd.tmpfiles.rules = [
        "d /var/cache/kid-backup/restic 0700 restic restic -"
        "d ${metricsDir} 0775 root restic -"
      ];

      # Passwords, the REST server's logins and the laptops' join files;
      # only adds what's missing, so it's safe at every boot.
      systemd.services.kid-backup-setup = {
        description = "kid-backup passwords and logins";
        wantedBy = [ "multi-user.target" ];
        before = [ "restic-rest-server.service" "restic-rest-server.socket" ];
        after = [ "systemd-tmpfiles-setup.service" ];
        environment.KID_BACKUP_CONFIG = "/etc/kid-backup/config.json";
        serviceConfig = {
          Type = "oneshot";
          RemainAfterExit = true;
          UMask = "0077";
          ExecStart = "${kid-backup}/bin/kid-backup setup";
        };
      };
      systemd.services.restic-rest-server.wants = [ "kid-backup-setup.service" ];

      # Daily: thin out old snapshots, check every repository. As the REST
      # server's own user, so file ownership stays consistent.
      systemd.services.kid-backup-maintain = jobDefaults // {
        description = "Tidy and check the kid backups";
        after = [ "kid-backup-setup.service" ];
        serviceConfig = jobDefaults.serviceConfig // {
          User = "restic";
          Group = "restic";
          UMask = "0027";
          ExecStart = "${kid-backup}/bin/kid-backup maintain";
        };
      };
      systemd.timers.kid-backup-maintain = {
        wantedBy = [ "timers.target" ];
        timerConfig = { OnCalendar = "*-*-* 03:30"; Persistent = true; };
      };

      # Weekly: restore the latest backups into a scratch folder and open
      # every file the way the apps would.
      systemd.services.kid-backup-drill = jobDefaults // {
        description = "Test-restore the kid backups";
        after = [ "kid-backup-setup.service" "restic-rest-server.socket" ];
        script = "kid-backup drill";
      };
      systemd.timers.kid-backup-drill = {
        wantedBy = [ "timers.target" ];
        timerConfig = { OnCalendar = "Sun *-*-* 04:30"; Persistent = true; };
      };

      # Daily: second copies (cloud; a USB disk if plugged in).
      systemd.services.kid-backup-copy = lib.mkIf (cfg.copies != [ ]) (jobDefaults // {
        description = "Copy the kid backups to the second copies";
        wants = [ "network-online.target" ];
        after = [ "network-online.target" "kid-backup-setup.service" "restic-rest-server.socket" ];
        script = "kid-backup copy";
      });
      systemd.timers.kid-backup-copy = lib.mkIf (cfg.copies != [ ]) {
        wantedBy = [ "timers.target" ];
        timerConfig = { OnCalendar = "*-*-* 04:00"; Persistent = true; RandomizedDelaySec = "30min"; };
      };
    })

    (lib.mkIf isServer {
      # A USB copy starts as soon as its disk is plugged in.
      systemd.services = lib.listToAttrs (map (c: lib.nameValuePair "kid-backup-copy-${c.name}" (jobDefaults // {
        description = "Copy the kid backups to the USB disk ${c.usbLabel}";
        wantedBy = [ (deviceUnit c.usbLabel) ];
        after = [ (deviceUnit c.usbLabel) "kid-backup-setup.service" "restic-rest-server.socket" ];
        script = "kid-backup copy ${c.name}";
      })) usbCopies);
    })

    (lib.mkIf (isServer && cfg.metrics) {
      services.prometheus.exporters.node.extraFlags = [ "--collector.textfile.directory=${metricsDir}" ];
    })
  ]);
}
