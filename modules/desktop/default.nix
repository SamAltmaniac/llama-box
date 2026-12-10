# Local desktop on the RTX 5070: XMonad + Xmobar + Rofi + Ghostty + Firefox,
# Zathura, Emacs, Neovim, Zed, fish shell.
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

  llmStatus = pkgs.writeShellScript "xmobar-llm" ''
    dot() {
      if ${pkgs.systemd}/bin/systemctl is-active --quiet "$1"; then
        printf '<fc=#74dfc4>● %s</fc>' "$2"
      else
        printf '<fc=#91889b>○ %s</fc>' "$2"
      fi
    }
    dot llama-server.service llm
  '';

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
               , Run Date "<fc=#74dfc4>%a %d %b</fc>  <fc=#ffe261>%H:%M</fc>" "date" 100
               ]
           , sepChar = "%"
           , alignSep = "}{"
           , template = " %XMonadLog% }{ %llm%   %gpu%   %cpu%   %memory%   %date% "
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
