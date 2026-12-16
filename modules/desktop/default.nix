# Local desktop on the RTX 5070: XMonad + Xmobar + Rofi + Ghostty + Firefox,
# Zathura, Emacs, Neovim, Zed, Yazi, fish shell.
# LaserWave colours, Iosevka. Dotfiles are linked into the user's ~/.config
# from the Nix store, so the repo is the source of truth. Edit them here,
# not in ~/.config.
{ config, lib, pkgs, settings, ... }:
let
  user = settings.user.name;
  home = "/home/${user}";
  nvidiaSmi = "${config.hardware.nvidia.package.bin}/bin/nvidia-smi";

  # Xmobar helpers ----------------------------------------------------------
  # One entry per card, e.g. "gpu 5070 12% 3.1/12G  5060Ti 40% 10.2/16G".
  gpuStatus = pkgs.writeShellScript "xmobar-gpu" ''
    ${nvidiaSmi} --query-gpu=name,utilization.gpu,memory.used,memory.total \
      --format=csv,noheader,nounits 2>/dev/null \
      | ${pkgs.gawk}/bin/awk -F', ' '
          { n = $1; sub(/^NVIDIA /, "", n); sub(/^GeForce /, "", n); sub(/^RTX /, "", n); gsub(/ /, "", n)
            out = out sprintf("%s<fc=#91889b>%s</fc> %s%% %.1f/%.0fG", (NR > 1 ? "  " : ""), n, $2, $3/1024, $4/1024) }
          END { if (NR) printf "<fc=#b381c5>gpu</fc> %s", out }'
  '';

  # "● llm :8080": green while llama-server runs, grey when stopped. The port
  # comes from settings.llm.port, the same value llama-server is started with.
  llmStatus = pkgs.writeShellScript "xmobar-llm" ''
    dot() {
      if ${pkgs.systemd}/bin/systemctl is-active --quiet "$1"; then
        printf '<fc=#74dfc4>● %s</fc>' "$2"
      else
        printf '<fc=#91889b>○ %s</fc>' "$2"
      fi
    }
    dot llama-server.service "llm :${toString settings.llm.port}"
  '';

  # Storage link health, e.g. "chipset 8.0 GT/s x4  sata ● ● ● ●".
  # The CPU-to-chipset PCIe link (00:01.1) carries all four onboard SATA
  # ports. It was forced to Gen3 with a UEFI variable that a BIOS reset,
  # CMOS clear or flash quietly undoes, which drops the RAID from ~2.2 GB/s
  # to ~830 MB/s. Red unless the link is 8 GT/s.
  #
  # Then one dot per drive in settings.sataDrives, always in that order
  # (840 850 860 870 by default), whatever sdX names the drives got this boot:
  #   mint ●  linked at 6.0 Gbps and an in-sync member of an md array
  #   red ●   there, but on a slower link (the 840 has dropped to 3.0/1.5
  #           Gbps before) or not in an assembled array
  #   red ○   not detected at all
  # Any drive that isn't mint is also named after the dots with the reason,
  # e.g. "sata ● ○ ● ●  850 off". Plain sysfs and /dev/disk/by-id, no root.
  chipsetLink = "0000:00:01.1";
  sataDrives = settings.sataDrives or [ ];
  linkStatus = pkgs.writeShellScript "xmobar-link" ''
    red='#ff3e7b' ok='#74dfc4' label='#91889b'
    d=/sys/bus/pci/devices/${chipsetLink}
    speed=$(cat "$d/current_link_speed" 2>/dev/null) # e.g. "8.0 GT/s PCIe"
    width=$(cat "$d/current_link_width" 2>/dev/null)
    case "$speed" in
      8*) c=$ok ;;
      *) c=$red ;;
    esac
    speed=''${speed% PCIe}
    printf '<fc=%s>chipset</fc> <fc=%s>%s x%s</fc>' "$label" "$c" "''${speed:-?}" "''${width:-?}"

    # drive <label> <by-id prefix>: prints its dot; adds to $bad if not ok.
    bad=""
    drive() {
      local name=$1 dev="" link spd problem="" p part h
      for p in /dev/disk/by-id/ata-"$2"*; do
        case "$p" in *-part*) continue ;; esac
        [ -e "$p" ] && { dev=$(readlink -f "$p"); dev=''${dev##*/}; break; }
      done
      if [ -z "$dev" ] || [ ! -e "/sys/block/$dev" ]; then
        printf ' <fc=%s>○</fc>' "$red"; bad="$bad $name off"; return
      fi
      # The block device's sysfs path runs through its ATA port, ".../ataN/...".
      link=$(readlink -f "/sys/block/$dev")
      if [[ $link =~ /ata([0-9]+)/ ]]; then
        spd=$(cat "/sys/class/ata_link/link''${BASH_REMATCH[1]}/sata_spd" 2>/dev/null)
      fi
      case "$spd" in
        6.0*) ;;
        [0-9]*) problem="''${spd%% *}G" ;; # e.g. "3.0 Gbps" -> 3.0G
        *) problem=down ;;                  # "<unknown>": link down
      esac
      # In sync in an md array: a partition held by mdN whose member state
      # says in_sync.
      if [ -z "$problem" ]; then
        problem=raid
        for part in /sys/block/"$dev"/"$dev"*; do
          for h in "$part"/holders/md*; do
            [ -e "$h" ] || continue
            grep -q in_sync "/sys/block/''${h##*/}/md/dev-''${part##*/}/state" 2>/dev/null && problem=""
          done
        done
      fi
      if [ -z "$problem" ]; then
        printf ' <fc=%s>●</fc>' "$ok"
      else
        printf ' <fc=%s>●</fc>' "$red"; bad="$bad $name $problem"
      fi
    }

    printf '  <fc=%s>sata</fc>' "$label"
    ${lib.concatMapStrings (d: ''
      drive ${lib.escapeShellArg d.name} ${lib.escapeShellArg d.id}
    '') sataDrives}
    [ -n "$bad" ] && printf '  <fc=%s>%s</fc>' "$red" "''${bad# }"
    true
  '';

  # Canberra weather from the Bureau of Meteorology, e.g.
  # "󰖕 21° 12/27 󰖗 0.4mm 30%  ⚠ Severe Thunderstorm". Which station, forecast
  # area and feeds come from settings.weather; see xmobar-weather.py for what
  # each part means and how gently it polls. Click it to open BOM's page.
  weather = settings.weather or null;
  weatherStatus = pkgs.writeShellScript "xmobar-weather" ''
    exec ${pkgs.python3}/bin/python3 -I ${./xmobar-weather.py} \
      ${lib.escapeShellArgs [
        weather.station weather.forecastArea
        weather.observations weather.forecasts weather.warnings
      ]}
  '';

  # Bar sections, right of the window title, joined by a "|" separator.
  sep = " <fc=#3e3549>|</fc> ";
  rightSections =
    [ "%llm%" "%link%" "%gpu%" "%cpu%" "%memory%" ]
    ++ lib.optional (weather != null) "<action=`firefox ${weather.url}`>%weather%</action>"
    ++ [ "%date%" ];

  xmobarrc = pkgs.writeText "xmobarrc" ''
    Config { font = "Iosevka Nerd Font Bold 11"
           , bgColor = "#27212e"
           , fgColor = "#ffffff"
           , position = TopH 26
           , border = BottomB
           , borderColor = "#3e3549"
           , lowerOnStart = True
           , hideOnStart = False
           , allDesktops = True
           , persistent = True
           , commands =
               [ Run XMonadLog
               , Run Cpu [ "-t", "<fc=#eb64b9>cpu</fc> <total>%"
                         , "-L", "20", "-H", "70"
                         , "--normal", "#ffffff", "--high", "#ff3e7b" ] 20
               , Run Memory [ "-t", "<fc=#40b4c4>mem</fc> <usedratio>%" ] 20
               , Run Com "${gpuStatus}" [] "gpu" 20
               , Run Com "${llmStatus}" [] "llm" 50
               , Run Com "${linkStatus}" [] "link" 600
               ${lib.optionalString (weather != null) '', Run Com "${weatherStatus}" [] "weather" 600''}
               , Run Date "<fc=#74dfc4>%a %d %b</fc>  <fc=#ffe261>%H:%M</fc>" "date" 100
               ]
           , sepChar = "%"
           , alignSep = "}{"
           , template = " %XMonadLog% }{ ${lib.concatStringsSep sep rightSections} "
           }
  '';
in
{
  services.xserver = {
    enable = true;
    windowManager.xmonad = {
      enable = true;
      enableContribAndExtras = true;
      config = builtins.readFile ./xmonad.hs;
    };
  };
  services.displayManager.defaultSession = "none+xmonad";

  programs.firefox.enable = true;

  # Fish as the login shell (programs.fish adds it to /etc/shells).
  programs.fish.enable = true;
  users.users.${user}.shell = pkgs.fish;

  programs.neovim.enable = true;

  # Yazi terminal file manager. The nixpkgs wrapper already puts its preview
  # helpers (poppler, ffmpeg, imagemagick, chafa, 7zz, fd, rg, fzf, zoxide) on
  # its PATH; Ghostty shows image previews natively.
  programs.yazi.enable = true;
  # The NixOS module has no fish integration (that's Home Manager), so add the
  # upstream `y` wrapper: quitting yazi with `q` leaves fish in yazi's last
  # directory (`Q` quits without changing directory).
  programs.fish.interactiveShellInit = ''
    function y
      set -l tmp (mktemp -t "yazi-cwd.XXXXXX")
      command yazi $argv --cwd-file="$tmp"
      if read -z cwd < "$tmp"; and [ "$cwd" != "$PWD" ]; and test -d "$cwd"
        builtin cd -- "$cwd"
      end
      command rm -f -- "$tmp"
    end
  '';

  # PDFs open in Zathura by default (rofi/Firefox "open with").
  xdg.mime.defaultApplications."application/pdf" = "org.pwmt.zathura.desktop";

  fonts.packages = [ pkgs.nerd-fonts.iosevka ];
  fonts.fontconfig.defaultFonts.monospace = [ "Iosevka Nerd Font" ];

  environment.systemPackages = with pkgs; [
    ghostty
    rofi
    xmobar
    xsetroot
    papirus-icon-theme

    # Zathura with the MuPDF PDF backend (plus PostScript/DjVu/comics).
    (zathura.override { useMupdf = true; })
    emacs
    zed-editor # command: zeditor
  ];

  # Link the dotfiles into the user's ~/.config on every boot / switch.
  systemd.tmpfiles.rules = [
    "d ${home}/.config 0755 ${user} users -"
    "d ${home}/.config/ghostty 0755 ${user} users -"
    "d ${home}/.config/rofi 0755 ${user} users -"
    "d ${home}/.config/xmobar 0755 ${user} users -"
    "d ${home}/.config/zathura 0755 ${user} users -"
    "L+ ${home}/.config/zathura/zathurarc - - - - ${./zathurarc}"
    "L+ ${home}/.config/ghostty/config - - - - ${./ghostty.conf}"
    "L+ ${home}/.config/rofi/config.rasi - - - - ${./rofi.rasi}"
    "L+ ${home}/.config/xmobar/xmobarrc - - - - ${xmobarrc}"
  ];
}
