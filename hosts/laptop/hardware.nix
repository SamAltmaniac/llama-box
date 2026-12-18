# Dell Precision 5680: 13th-gen Intel Core H (Raptor Lake), Intel Iris Xe
# graphics driving the panel, NVIDIA RTX 2000 Ada Laptop (AD107, sm_89)
# for CUDA, PRIME offload between them. Intel Wi-Fi/Bluetooth.
# Filesystems come from disko.nix. If the installed system misses a driver,
# compare with `nixos-generate-config --no-filesystems --show-hardware-config`.
{ config, lib, pkgs, modulesPath, settings, ... }:
{
  imports = [ (modulesPath + "/installer/scan/not-detected.nix") ];

  # vmd: Dell ships many Precisions with the NVMe behind Intel VMD ("RAID
  # On" in the BIOS). With this module the installer and initrd see the
  # disk either way; switching the BIOS to AHCI/NVMe is still simpler.
  boot.initrd.availableKernelModules = [
    "xhci_pci" "thunderbolt" "vmd" "nvme" "usbhid" "usb_storage" "sd_mod"
  ];
  boot.kernelModules = [ "kvm-intel" ];

  hardware.cpu.intel.updateMicrocode = true;
  hardware.enableRedistributableFirmware = true;
  nixpkgs.hostPlatform = lib.mkDefault "x86_64-linux";

  # --------------------------------------------------------------- graphics
  hardware.graphics = {
    enable = true;
    # Video decode/encode on the Intel GPU (Firefox, mpv), so the NVIDIA
    # card can stay asleep while watching video.
    extraPackages = with pkgs; [ intel-media-driver vpl-gpu-rt ];
  };
  environment.sessionVariables.LIBVA_DRIVER_NAME = "iHD";

  # "modesetting" first: X runs on the Intel GPU.
  services.xserver.videoDrivers = [ "modesetting" "nvidia" ];
  hardware.nvidia = {
    # NVIDIA recommends the open modules for Turing and newer (Ada included).
    open = true;
    package = config.boot.kernelPackages.nvidiaPackages.production;
    modesetting.enable = true;
    # Power the card off (runtime D3) whenever nothing uses it.
    powerManagement.enable = true;
    powerManagement.finegrained = true;
    prime = {
      offload.enable = true;
      # Adds `nvidia-offload <program>` to run one program on the RTX card.
      offload.enableOffloadCmd = true;
      inherit (settings.gpu) intelBusId nvidiaBusId;
    };
  };

  # ----------------------------------------------------------------- webcam
  # Raptor Lake's IPU6 is the "ipu6ep" variant.
  hardware.ipu6 = lib.mkIf settings.webcam {
    enable = true;
    platform = "ipu6ep";
  };

  # ------------------------------------------------------------------ power
  services.thermald.enable = true; # Intel thermal limits, fewer fan spikes
  services.power-profiles-daemon.enable = true; # `powerprofilesctl set power-saver`
  services.upower.enable = true;
  services.fwupd.enable = true; # Dell ships BIOS/firmware via LVFS: `fwupdmgr update`

  hardware.bluetooth = {
    enable = true;
    powerOnBoot = false;
  };
}
