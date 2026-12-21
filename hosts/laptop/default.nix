# laptop: the coding laptop. Same desktop and shell as llama
# (modules/desktop), plus what a laptop needs: Wi-Fi, sound, power, screen
# lock, external monitors. Hardware: hardware.nix. Install: docs/laptop.md.
{ config, lib, pkgs, settings, ... }:
let
  user = settings.user.name;
in
{
  imports = [
    ./hardware.nix
    ../../modules/desktop
    ../../modules/agents.nix
  ]
  # A fresh install lays the disk out with disko; an existing install keeps
  # its partitions, described by its own generated hardware config.
  ++ (if settings.disk != null then [ ./disko.nix ]
      else if builtins.pathExists ./hardware-configuration.nix then [ ./hardware-configuration.nix ]
      else throw ''
        hosts/laptop/hardware-configuration.nix is missing. settings.disk = null
        keeps the laptop's current partitions, so copy them in first:
          cp /etc/nixos/hardware-configuration.nix hosts/laptop/
          git add hosts/laptop/hardware-configuration.nix
        (Flakes only see files git knows about.) See docs/laptop.md.'');

  assertions = [{
    assertion = builtins.elem settings.boot.loader [ "systemd-boot" "grub" ];
    message = "hosts/laptop/settings.nix: boot.loader must be \"systemd-boot\" or \"grub\"";
  }];

  networking.hostName = settings.hostName;
  time.timeZone = settings.timeZone;
  i18n.defaultLocale = "en_AU.UTF-8";

  # ---------------------------------------------------------------- nixpkgs
  nixpkgs.config = {
    allowUnfree = true;
    # RTX 2000 Ada: anything built with CUDA here targets sm_89 only.
    cudaCapabilities = [ "8.9" ];
  };

  nix.settings = {
    experimental-features = [ "nix-command" "flakes" ];
    trusted-users = [ "root" user ];
  };
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 21d";
  };

  # ------------------------------------------------------------------- boot
  boot.loader.systemd-boot.enable = settings.boot.loader == "systemd-boot";
  boot.loader.grub = lib.mkIf (settings.boot.loader == "grub") {
    enable = true;
    efiSupport = true;
    device = "nodev";
  };
  boot.loader.efi = {
    canTouchEfiVariables = true;
    efiSysMountPoint = settings.boot.efiMountPoint;
  };

  # --------------------------------------------------------------- network
  # Wi-Fi: `nmtui` in a terminal.
  networking.networkmanager.enable = true;

  # Reaches llama (llama-server, the tutor, Grafana) by name.
  # One-time: sudo tailscale up
  services.tailscale.enable = true;

  # Nothing is open to the Wi-Fi; SSH works over Tailscale only.
  networking.firewall = {
    enable = true;
    trustedInterfaces = [ "tailscale0" ];
  };

  # ------------------------------------------------------------ users/ssh
  users.users.${user} = {
    isNormalUser = true;
    extraGroups = [ "wheel" "video" "audio" "networkmanager" ];
    initialPassword = settings.user.initialPassword;
    openssh.authorizedKeys.keys = settings.user.sshKeys;
  };
  security.sudo.wheelNeedsPassword = true;

  services.openssh = {
    enable = true;
    openFirewall = false; # tailscale0 is trusted above
    settings = {
      PermitRootLogin = "no";
      PasswordAuthentication = settings.user.sshKeys == [ ];
    };
  };

  # ----------------------------------------------------------------- sound
  services.pulseaudio.enable = false;
  security.rtkit.enable = true;
  services.pipewire = {
    enable = true;
    alsa.enable = true;
    pulse.enable = true;
  };

  # ------------------------------------------------------- lid, lock, input
  services.logind.settings.Login = {
    HandleLidSwitch = "suspend";
    HandleLidSwitchExternalPower = "suspend";
    # Lid closed with an external monitor plugged in: keep working.
    HandleLidSwitchDocked = "ignore";
  };

  # Locks the screen on suspend, on Super+Ctrl+l (loginctl lock-session),
  # and after 10 minutes idle. LaserWave background colour.
  programs.xss-lock = {
    enable = true;
    lockerCommand = "${pkgs.i3lock}/bin/i3lock -n -c 27212e";
  };
  services.xserver.displayManager.sessionCommands = ''
    ${pkgs.xset}/bin/xset s 600 600 dpms 900 900 900
  '';

  services.libinput = {
    enable = true;
    touchpad = {
      tapping = true;
      naturalScrolling = true;
      disableWhileTyping = true;
    };
  };

  # Brightness keys without root: brightnessctl's udev rule (video group).
  services.udev.packages = [ pkgs.brightnessctl ];

  # External monitors: autorandr applies a saved layout when screens are
  # plugged in (save one with `autorandr --save <name>` after arranging it
  # in arandr). Super+Shift+m re-detects by hand.
  services.autorandr.enable = true;

  services.fstrim.enable = true;

  environment.systemPackages = with pkgs; [
    git
    vim
    tmux
    htop
    pciutils
    usbutils
    nvtopPackages.full # Intel + NVIDIA
    brightnessctl
    wireplumber # wpctl, for the volume keys
    pavucontrol
    arandr
    autorandr
    powertop
  ];

  system.stateVersion = settings.stateVersion;
}
