# kid-backup on llama: the backup server for her laptop, plus llama's own
# state from the kid apps. Settings: settings.nix, `backup`.
{ config, lib, settings, ... }:
let
  b = settings.backup or { enable = false; };
  owui = config.services.open-webui;
  laptops = b.laptops or [ ];
  kidHome = "/home/${(import ../../hosts/kidbook/settings.nix).kid.name}";
in
{
  imports = [ ./default.nix ];

  services.kid-backup = lib.mkIf b.enable {
    enable = true;
    role = "server";
    parent = settings.user.name;
    server.clients = laptops;
    server.clientNamed = lib.genAttrs laptops (_: import ./names.nix kidHome);
    copies = b.copies or [ ];
    keep = lib.mkIf (b ? keep) b.keep;
    staleHours = { ${settings.hostName} = 26; "*" = b.laptopStaleHours or 72; };

    paths = lib.optionals owui.enable [
      # Her tutor chats (in webui.db, copied safely below), the diary with its
      # pictures (data/journal), uploads, and the tutor's secret key.
      "${owui.stateDir}/data"
      "/var/lib/llama-tutor"
    ] ++ lib.optionals (settings.stories.enable or false) [
      "/var/lib/storybook" # prepared and approved picture books
    ] ++ lib.optionals (settings.clockCalendar.enable or false) [
      "/var/lib/clock-calendar/events.json" # birthdays
    ] ++ [
      "/var/lib/learning-note" # weekly parent notes (modules/learning-note); skipped until it exists
    ];
    sqlite = lib.optionals owui.enable [ "${owui.stateDir}/data/webui.db" ];
    exclude = [
      "${owui.stateDir}/data/cache" # Whisper model, audio cache: downloads again
      "/var/lib/storybook/cache"
    ];
    stopForRestore = lib.optionals owui.enable [ "open-webui.service" ];
    named = {
      tutor = [ "${owui.stateDir}/data" ];
      chats = [ "${owui.stateDir}/data/webui.db" ];
      diary = [ "${owui.stateDir}/data/journal" ];
      stories = [ "/var/lib/storybook" ];
      calendar = [ "/var/lib/clock-calendar/events.json" ];
    };

    # Not hers, or rebuilt/downloaded again: `kid-backup status` won't list
    # these as "not backed up".
    stateIgnore = [
      "nixos" "systemd" "private" "kid-backup" "prometheus2" "grafana"
      "grafana-secrets" "tailscale" "kokoro-tts" "nvidia-persistenced"
      "llama-secrets" "llama-server" "logrotate" "dhcpcd" "lastlog" "sudo"
      "machines" "portables" "udisks2" "upower" "fwupd" "colord" "alsa"
      "bluetooth" "NetworkManager" "AccountsService" "lightdm" "lightdm-data"
      "display-manager" "cups" "geoclue" "polkit-1" "power-profiles-daemon"
      "boltd" "flatpak" "containers" "docker" "libvirt"
    ];
  };
}
