# NixOS minimal installer + the BCM4331 Wi-Fi firmware, git and the repo's
# flake settings, so kidbook can be installed over Wi-Fi.
{ lib, pkgs, modulesPath, ... }:
{
  imports = [ (modulesPath + "/installer/cd-dvd/installation-cd-minimal.nix") ];

  nixpkgs.config.allowUnfree = true;
  hardware.firmware = [ pkgs.b43Firmware_6_30_163_46 pkgs.b43Firmware_5_1_138 ];

  # nmtui is friendlier than wpa_cli for joining Wi-Fi.
  networking.wireless.enable = lib.mkForce false;
  networking.networkmanager.enable = true;

  nix.settings.experimental-features = [ "nix-command" "flakes" ];
  environment.systemPackages = [ pkgs.git pkgs.pciutils ];

  image.baseName = lib.mkForce "kidbook-installer";
}
