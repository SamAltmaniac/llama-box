# NixOS minimal installer + the BCM4331 Wi-Fi firmware, git and the repo's
# flake settings, so kidbook can be installed over Wi-Fi.
{ lib, pkgs, modulesPath, ... }:
{
  imports = [
    (modulesPath + "/installer/cd-dvd/installation-cd-minimal.nix")
    # Never touch the faulty NVIDIA GPU; also sets the firmware to boot on
    # Intel, so the installed system comes up on Intel.
    ./intel-gpu.nix
  ];

  # The installer may be running on whichever GPU the firmware picked before
  # intel-gpu-pref fixed that. Stay on the firmware's framebuffer (no i915,
  # no nouveau), so the console shows either way.
  boot.blacklistedKernelModules = [ "i915" ];
  boot.kernelParams = [ "i915.modeset=0" ];

  nixpkgs.config.allowUnfree = true;
  hardware.firmware = [ pkgs.b43Firmware_6_30_163_46 ];

  # nmtui is friendlier than wpa_cli for joining Wi-Fi.
  networking.wireless.enable = lib.mkForce false;
  networking.networkmanager.enable = true;

  nix.settings.experimental-features = [ "nix-command" "flakes" ];
  environment.systemPackages = [ pkgs.git pkgs.pciutils ];

  image.baseName = lib.mkForce "kidbook-installer";
}
