# kidbook: a child's laptop for the voice tutor on llama.
# Hardware: hardware.nix. Desktop (xmonad + clickable dock): modules/kid-desktop.
# Install and day-to-day upkeep: docs/kidbook.md.
{ config, lib, pkgs, settings, ... }:
let
  parent = settings.parent;
in
{
  imports = [
    ./hardware.nix
    ./disko.nix
    ../../modules/kid-desktop
    ../../modules/kid-remote
    ../../modules/screen-time # settings.screenTime
  ];

  # Story time: llama opens picture books (Zathura) and videos (mpv) on
  # this screen over Tailscale (modules/kid-remote).
  services.kid-remote = {
    enable = true;
    user = settings.kid.name;
    parent = settings.parent.name;
  };

  networking.hostName = settings.hostName;
  time.timeZone = settings.timeZone;
  i18n.defaultLocale = "en_AU.UTF-8";

  nixpkgs.config.allowUnfree = true; # Broadcom Wi-Fi firmware

  nix.settings = {
    experimental-features = [ "nix-command" "flakes" ];
    # Lets llama push builds here: nixos-rebuild --target-host (docs/kidbook.md).
    trusted-users = [ "root" parent.name ];
  };
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 21d";
  };

  # ------------------------------------------------------------------- boot
  boot.loader.systemd-boot.enable = true;
  # Apple's firmware boots \EFI\BOOT\BOOTX64.EFI (which bootctl always
  # installs) from the only bootable disk; writing Apple NVRAM is skipped.
  boot.loader.efi.canTouchEfiVariables = false;
  boot.loader.timeout = 0; # no boot menu; hold Space at power-on to see it
  # Plymouth: a calm splash instead of scrolling text.
  boot.plymouth.enable = true;
  boot.kernelParams = [ "quiet" "splash" ];

  # --------------------------------------------------------------- network
  # Wi-Fi via NetworkManager. Only the parent can change networks.
  networking.networkmanager.enable = true;

  # Tailscale reaches the tutor on llama. One-time: sudo tailscale up
  services.tailscale.enable = true;

  networking.firewall = {
    enable = true;
    trustedInterfaces = [ "tailscale0" ];
  };

  # ------------------------------------------------------------- users/ssh
  users.mutableUsers = true;
  users.users.${parent.name} = {
    isNormalUser = true;
    description = "Parent";
    extraGroups = [ "wheel" "networkmanager" "video" ];
    initialPassword = parent.initialPassword;
    openssh.authorizedKeys.keys = parent.sshKeys;
  };
  security.sudo.wheelNeedsPassword = true;

  services.openssh = {
    enable = true;
    settings = {
      PermitRootLogin = "no";
      PasswordAuthentication = parent.sshKeys == [ ];
      AllowUsers = [ parent.name ];
    };
  };

  # A stray tap of the power key (top right, next to the volume keys) would
  # shut the laptop down. Holding it still forces power-off.
  services.logind.settings.Login = {
    HandlePowerKey = "ignore";
    HandleLidSwitch = "suspend";
  };

  environment.systemPackages = with pkgs; [
    git
    vim
    htop
    pciutils
    usbutils
    smartmontools
  ];

  system.stateVersion = "26.11";
}
