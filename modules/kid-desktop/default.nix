# Child's desktop for kidbook: llama-box's XMonad + Xmobar in LaserWave
# colours, but with
#   - automatic login, one full-screen app at a time, no stray hotkeys
#   - a clickable dock at the bottom (xmobar): one row of big picture
#     tiles, one per thing made for her (`dockApps`)
#   - a slim top bar: the clock (a button to the clock and calendar),
#     volume and brightness buttons with bars, battery, Wi-Fi
#   - Firefox locked to the tutor, with the microphone and autoplay
#     pre-allowed there so voice chat never shows a permission prompt
#   - Andika, a typeface designed for children learning to read
#
# Add buttons to `dockApps` below, the keys in ./xmonad.hs, and the
# settings in hosts/kidbook/settings.nix.
{ config, lib, pkgs, settings, ... }:
let
  kid = settings.kid.name;
  home = "/home/${kid}";

  # ---------------------------------------------------------------- tutor URL
  urlParts = builtins.match "(https?)://([^/:]+)(:[0-9]+)?(/.*)?" settings.tutorUrl;
  scheme = builtins.elemAt urlParts 0;
  host = builtins.elemAt urlParts 1;
  port = builtins.elemAt urlParts 2;
  # Origin for site permissions, e.g. https://llama.tail1234.ts.net:4443
  tutorOrigin = "${scheme}://${host}${if port == null then "" else port}";

  # A tutor mode (an Open WebUI model id) opened straight from its URL.
  tutorBase = lib.removeSuffix "/" settings.tutorUrl;
  tutorMode = model: "${tutorBase}/?model=${model}";

  # LaserWave
  c = {
    bg = "#27212e";
    bgAlt = "#3e3549";
    fg = "#ffffff";
    gray = "#91889b";
    pink = "#eb64b9";
    blue = "#40b4c4";
    mint = "#74dfc4";
    purple = "#b381c5";
    yellow = "#ffe261";
    red = "#ff3e7b";
  };

  # ----------------------------------------------------------- dock apps
  # Everything made for her gets a button here, in dock order.
  #   id      `kid-open <id>` (also what the xmonad keys and scripts call)
  #   emoji   the picture, which is all the dock shows (she can't read yet)
  #   label   its name, for grown-ups (comments, docs)
  #   colour  the button's underline
  #   run     shell code that shows the app: `web URL` or `raise CLASS || exec CMD`
  # Web pages all share ONE kiosk Firefox window: a button loads its page
  # there (see the open_newwindow pref below), so she never meets tabs.
  dockApps = [
    { id = "tutor";   emoji = "🦉"; label = "Tutor";   colour = c.pink;   run = web settings.tutorUrl; }
    { id = "stories"; emoji = "📖"; label = "Stories"; colour = c.yellow; run = web (tutorMode "storytime"); }
    { id = "maths";   emoji = "🔢"; label = "Maths";   colour = c.blue;   run = web (tutorMode "maths"); }
    { id = "diary";   emoji = "📔"; label = "Diary";   colour = c.purple; run = web (tutorMode "journal"); }
    # Letters & Sounds: trace letters with the pen, hear them, build words.
    { id = "letters"; emoji = "🔤"; label = "Letters"; colour = c.blue;   run = web "${tutorOrigin}/letters/"; }
    # Show and tell: she talks about a drawing; it becomes a diary page.
    { id = "showtell"; emoji = "🎤"; label = "Show";   colour = c.mint;   run = web (tutorMode "showtell"); }
    # Music Time: piano, copy-the-tune and rhythm games, served by llama.
    { id = "music";   emoji = "🎹"; label = "Music";   colour = c.yellow; run = web "${tutorOrigin}/music/"; }
    # Turtle Code: steer a turtle with picture blocks.
    { id = "turtle";  emoji = "🐢"; label = "Code";    colour = c.mint;   run = web "${tutorOrigin}/turtle/"; }
    # Keyboard & Mouse Games: find the letter, pop the balloon.
    { id = "keys";    emoji = "⌨️"; label = "Keys";    colour = c.purple; run = web "${tutorOrigin}/games/"; }
    { id = "paint";   emoji = "🎨"; label = "Paint";   colour = c.mint;
      run = "raise tuxpaint || exec ${pkgs.tuxpaint}/bin/tuxpaint --fullscreen --native"; }
    { id = "games";   emoji = "🧩"; label = "Games";   colour = c.pink;
      run = "raise gcompris || exec ${pkgs.gcompris}/bin/gcompris-qt"; }
    # Plain pressure-sensitive drawing book for the Wacom pen: ./sketchbook
    { id = "sketch";  emoji = "✏️"; label = "Sketch";  colour = c.blue;
      run = "raise sketchbook || exec sketchbook"; }
  ];
  # Opened from the clock rather than a dock button.
  extraOpens = [
    { id = "clock"; run = web "${tutorOrigin}/clock/"; }
  ];

  web = url: "exec firefox --kiosk ${lib.escapeShellArg url}";

  # ------------------------------------------------------------- commands
  kidOpen = pkgs.writeShellScriptBin "kid-open" ''
    raise() { ${pkgs.wmctrl}/bin/wmctrl -x -a "$1"; }
    case "''${1:-}" in
    ${lib.concatMapStrings (a: "  ${a.id}) ${a.run} ;;\n") (dockApps ++ extraOpens)}
      *) echo "usage: kid-open ${lib.concatMapStringsSep "|" (a: a.id) (dockApps ++ extraOpens)}" >&2; exit 2 ;;
    esac
  '';

  wpctl = "${pkgs.wireplumber}/bin/wpctl";
  sink = "@DEFAULT_AUDIO_SINK@";
  kidVolume = pkgs.writeShellScriptBin "kid-volume" ''
    case "''${1:-}" in
      up)   ${wpctl} set-mute ${sink} 0
            ${wpctl} set-volume -l ${toString settings.maxVolume} ${sink} 10%+ ;;
      down) ${wpctl} set-volume ${sink} 10%- ;;
      mute) ${wpctl} set-mute ${sink} toggle ;;
      *) echo "usage: kid-volume up|down|mute" >&2; exit 2 ;;
    esac
  '';

  # Screen brightness never goes below 10%, so the screen can't go black.
  bctl = "${pkgs.brightnessctl}/bin/brightnessctl";
  kidBrightness = pkgs.writeShellScriptBin "kid-brightness" ''
    case "''${1:-}" in
      up)   ${bctl} -q -c backlight set 10%+ ;;
      down) pct=$(${bctl} -m -c backlight | cut -d, -f4 | tr -d %)
            if [ "''${pct:-0}" -gt 20 ]; then ${bctl} -q -c backlight set 10%-
            else ${bctl} -q -c backlight set 10%; fi ;;
      kbd-up)   ${bctl} -q -d 'smc::kbd_backlight' set 20%+ ;;
      kbd-down) ${bctl} -q -d 'smc::kbd_backlight' set 20%- ;;
      *) echo "usage: kid-brightness up|down|kbd-up|kbd-down" >&2; exit 2 ;;
    esac
  '';

  # Grown-ups' terminal (Cmd+Ctrl+Alt+Return). Ghostty needs OpenGL 4.3,
  # which the Ivy Bridge GPU lacks, so plain xterm in LaserWave.
  kidTerminal = pkgs.writeShellScriptBin "kid-terminal" ''
    exec ${pkgs.xterm}/bin/xterm -fa 'Iosevka Nerd Font' -fs 13 \
      -bg '${c.bg}' -fg '${c.fg}' -cr '${c.pink}' "$@"
  '';

  # ------------------------------------------------------------ dock bits
  # Five blocks, lit in `colour` up to the level, e.g. ▮▮▮▯▯ at 60%.
  # Arg: percent (0-100).
  bar = colour: ''
    lvl=$(( ($1 + 10) / 20 )); [ "$lvl" -gt 5 ] && lvl=5
    on=""; off=""
    i=0; while [ $i -lt 5 ]; do
      if [ $i -lt "$lvl" ]; then on="$on▮"; else off="$off▮"; fi
      i=$((i + 1))
    done
    printf '<fc=%s>%s</fc><fc=${c.bgAlt}>%s</fc>' "${colour}" "$on" "$off"
  '';

  volStatus = pkgs.writeShellScript "dock-volume" ''
    showbar() { ${bar "$2"} }
    out=$(${wpctl} get-volume ${sink} 2>/dev/null) # "Volume: 0.40 [MUTED]"
    pct=$(echo "$out" | ${pkgs.gawk}/bin/awk '{ printf "%d", $2 * 100 + 0.5 }')
    case "$out" in
      *MUTED*) showbar 0 '${c.gray}' ;;
      *) showbar "''${pct:-0}" '${c.mint}' ;;
    esac
  '';

  brightStatus = pkgs.writeShellScript "dock-brightness" ''
    showbar() { ${bar "$2"} }
    pct=$(${bctl} -m -c backlight 2>/dev/null | cut -d, -f4 | tr -d %)
    showbar "''${pct:-0}" '${c.yellow}'
  '';

  # Only shows up when Wi-Fi is down (the tutor needs it).
  wifiStatus = pkgs.writeShellScript "dock-wifi" ''
    if ${pkgs.networkmanager}/bin/nmcli -t -f TYPE,STATE device 2>/dev/null \
        | grep -q '^wifi:connected$'; then
      : # connected: show nothing
    else
      printf ' <fn=1>🚫</fn><fc=${c.red}> no wifi</fc> '
    fi
  '';

  # A button: emoji, a word, a rounded-look pill, clickable.
  button = cmd: emoji: word: colour:
    "<action=`${cmd}` button=1><box type=Bottom width=6 color=${colour}>"
    + "<fc=${c.fg},${c.bgAlt}:0>  <fn=1>${emoji}</fn> ${word}  </fc></box></action>";
  # A dock tile: just the picture on a pill with a coloured underline.
  tile = cmd: emoji: colour:
    "<action=`${cmd}` button=1><box type=Bottom width=6 color=${colour}>"
    + "<fc=${c.fg},${c.bgAlt}:0>  <fn=1>${emoji}</fn>  </fc></box></action>";
  # An icon-only button (volume and brightness).
  iconButton = cmd: emoji:
    "<action=`${cmd}` button=1><fn=1>${emoji}</fn></action>";

  open = "${kidOpen}/bin/kid-open";
  dockButtons = lib.concatMapStringsSep "  "
    (a: tile "${open} ${a.id}" a.emoji a.colour) dockApps;
  vol = "${kidVolume}/bin/kid-volume";
  bri = "${kidBrightness}/bin/kid-brightness";

  # Bottom: the dock, one row of picture tiles, centred.
  dockrc = pkgs.writeText "xmobarrc" ''
    Config { font = "Andika Bold 18"
           , additionalFonts = [ "Noto Color Emoji 18" ]
           , dpi = 192
           , bgColor = "${c.bg}"
           , fgColor = "${c.fg}"
           , position = BottomH 120
           , border = TopB
           , borderColor = "${c.pink}"
           , borderWidth = 4
           , lowerOnStart = True
           , hideOnStart = False
           , allDesktops = True
           , persistent = True
           , commands = [ ]
           , sepChar = "%"
           , alignSep = "}{"
           , template = "}${dockButtons}{"
           }
  '';

  # Top: a slim bar with the clock (a button that opens the clock and
  # calendar), then volume, brightness, battery and Wi-Fi.
  topbarrc = pkgs.writeText "topbar" ''
    Config { font = "Andika Bold 14"
           , additionalFonts = [ "Noto Color Emoji 14" ]
           , dpi = 192
           , bgColor = "${c.bg}"
           , fgColor = "${c.fg}"
           , position = TopH 100
           , border = BottomB
           , borderColor = "${c.bgAlt}"
           , borderWidth = 2
           , lowerOnStart = True
           , hideOnStart = False
           , allDesktops = True
           , persistent = True
           , commands =
               [ Run Com "${volStatus}" [] "vol" 5
               , Run Com "${brightStatus}" [] "bright" 10
               , Run Com "${wifiStatus}" [] "wifi" 50
               , Run Battery [ "-t", "<acstatus><fc=${c.mint}><left>%</fc>"
                             , "-L", "20", "--low", "${c.red}"
                             , "--", "-O", "<fn=1>⚡</fn> ", "-i", "<fn=1>🔌</fn> ", "-o", "<fn=1>🔋</fn> "
                             ] 300
               , Run Date "%a  <fc=${c.yellow}>%l:%M</fc>" "date" 100
               ]
           , sepChar = "%"
           , alignSep = "}{"
           , template = "  ${button "${open} clock" "🕰️" "%date%" c.yellow} }{ ${iconButton "${vol} down" "🔉"} %vol% ${iconButton "${vol} up" "🔊"}     ${iconButton "${bri} down" "🔅"} %bright% ${iconButton "${bri} up" "🔆"}     %battery%  %wifi%  "
           }
  '';
in
{
  imports = [ ./sketchbook ];

  assertions = [{
    assertion = urlParts != null;
    message = "hosts/kidbook/settings.nix: tutorUrl must look like https://host[:port]/path";
  }];

  # ----------------------------------------------------------------- users
  users.users.${kid} = {
    isNormalUser = true;
    description = settings.kid.description;
    # video: brightness. No wheel, no networkmanager.
    extraGroups = [ "video" "audio" ];
  };

  # --------------------------------------------------------------- session
  services.xserver = {
    enable = true;
    dpi = 192; # Retina: everything at 2x
    windowManager.xmonad = {
      enable = true;
      enableContribAndExtras = true;
      config = builtins.readFile ./xmonad.hs;
    };
    # No Ctrl+Alt+F1..F7 to a text console, no Ctrl+Alt+Backspace kill.
    serverFlagsSection = ''
      Option "DontVTSwitch" "true"
      Option "DontZap" "true"
    '';
    displayManager.lightdm.enable = true;
    displayManager.sessionCommands = ''
      ${pkgs.xrdb}/bin/xrdb -merge <<'EOF'
      Xft.dpi: 192
      Xcursor.size: 48
      EOF
      ${pkgs.xset}/bin/xset s 900 900 dpms 900 900 900
    '';
  };
  services.displayManager = {
    defaultSession = "none+xmonad";
    autoLogin = {
      enable = true;
      user = kid;
    };
  };
  environment.sessionVariables = {
    XCURSOR_SIZE = "48";
    GDK_SCALE = "2";
    GDK_DPI_SCALE = "0.5";
  };

  # ----------------------------------------------------------------- sound
  services.pulseaudio.enable = false;
  security.rtkit.enable = true;
  services.pipewire = {
    enable = true;
    alsa.enable = true;
    pulse.enable = true;
  };

  # Brightness without root: brightnessctl's udev rule (video group).
  services.udev.packages = [ pkgs.brightnessctl ];

  # --------------------------------------------------------------- Firefox
  programs.firefox = {
    enable = true;
    # Applies to every account on this laptop, the parent's included.
    policies = {
      Homepage = {
        URL = settings.tutorUrl;
        StartPage = "homepage";
        Locked = true;
      };
      # Voice chat and read-aloud work without prompts on the tutor only.
      Permissions = {
        Microphone = { Allow = [ tutorOrigin ]; BlockNewRequests = true; Locked = true; };
        Autoplay = { Allow = [ tutorOrigin ]; Default = "block-audio-video"; Locked = true; };
        Camera = { BlockNewRequests = true; Locked = true; };
        Location = { BlockNewRequests = true; Locked = true; };
        Notifications = { BlockNewRequests = true; Locked = true; };
      };
      WebsiteFilter = lib.mkIf settings.browser.lockToTutor {
        Block = [ "<all_urls>" ];
        # Match patterns ignore the port.
        Exceptions = [ "${scheme}://${host}/*" ] ++ settings.browser.allowedSites;
      };
      DisablePrivateBrowsing = true;
      DisableDeveloperTools = true;
      DisableFirefoxAccounts = true;
      DisableFirefoxStudies = true;
      DisablePocket = true;
      DisableTelemetry = true;
      DisableProfileImport = true;
      DontCheckDefaultBrowser = true;
      NoDefaultBookmarks = true;
      PasswordManagerEnabled = false;
      SearchSuggestEnabled = false;
      BlockAboutConfig = true;
      BlockAboutProfiles = true;
      ExtensionSettings."*".installation_mode = "blocked";
      OverrideFirstRunPage = "";
      OverridePostUpdatePage = "";
      # A button's URL replaces the page in the one kiosk window instead of
      # piling up hidden tabs.
      Preferences."browser.link.open_newwindow.override.external" = {
        Value = 1;
        Status = "locked";
      };
      UserMessaging = {
        ExtensionRecommendations = false;
        FeatureRecommendations = false;
        MoreFromMozilla = false;
        SkipOnboarding = true;
        UrlbarInterventions = false;
        Locked = true;
      };
    };
  };

  # ------------------------------------------------------------ apps/fonts
  environment.systemPackages = [
    kidOpen
    kidVolume
    kidBrightness
    kidTerminal
    pkgs.xmobar
    pkgs.xsetroot
    pkgs.wmctrl
    pkgs.brightnessctl
    pkgs.tuxpaint
    pkgs.gcompris
  ];

  fonts.packages = with pkgs; [
    andika
    noto-fonts-color-emoji
    nerd-fonts.iosevka
  ];
  fonts.fontconfig.defaultFonts = {
    sansSerif = [ "Andika" ];
    emoji = [ "Noto Color Emoji" ];
    monospace = [ "Iosevka Nerd Font" ];
  };

  # The dock config is linked from the Nix store on every boot / switch.
  systemd.tmpfiles.rules = [
    "d ${home}/.config 0755 ${kid} users -"
    "d ${home}/.config/xmobar 0755 ${kid} users -"
    "L+ ${home}/.config/xmobar/xmobarrc - - - - ${dockrc}"
    "L+ ${home}/.config/xmobar/topbar - - - - ${topbarrc}"
  ];
}
