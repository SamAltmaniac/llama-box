# Generic AMD desktop. On Intel, swap kvm-amd for kvm-intel and
# hardware.cpu.amd for hardware.cpu.intel.
# Filesystems come from disko.nix. If the installed system misses a driver,
# compare with `nixos-generate-config --no-filesystems --show-hardware-config`.
{ lib, modulesPath, ... }:
{
  imports = [ (modulesPath + "/installer/scan/not-detected.nix") ];

  boot.initrd.availableKernelModules = [
    "nvme" "xhci_pci" "ahci" "usbhid" "usb_storage" "sd_mod"
  ];
  boot.kernelModules = [ "kvm-amd" ];

  hardware.cpu.amd.updateMicrocode = true;
  hardware.enableRedistributableFirmware = true;

  nixpkgs.hostPlatform = lib.mkDefault "x86_64-linux";
}
