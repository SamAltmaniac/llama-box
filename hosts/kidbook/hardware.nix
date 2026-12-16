# Retina MacBook Pro, first generation: MacBookPro10,1 (15", mid 2012,
# Intel HD 4000 + NVIDIA GT 650M) or MacBookPro10,2 (13", late 2012,
# Intel only). Ivy Bridge i7, Broadcom BCM4331 Wi-Fi, Cirrus CS4206 audio,
# 2880x1800 (15") or 2560x1600 (13") panel.
# Filesystems come from disko.nix. If something is missing after install,
# compare with `nixos-generate-config --no-filesystems --show-hardware-config`.
{ config, lib, pkgs, modulesPath, settings, ... }:
let
  wl = settings.wifiDriver == "wl";
in
{
  imports = [ (modulesPath + "/installer/scan/not-detected.nix") ];

  assertions = [{
    assertion = builtins.elem settings.wifiDriver [ "b43" "wl" ];
    message = "kidbook settings.wifiDriver must be \"b43\" or \"wl\"";
  }];

  boot.initrd.availableKernelModules = [
    "xhci_pci" "ehci_pci" "ahci" "usbhid" "usb_storage" "sd_mod" "sdhci_pci"
  ];
  # applesmc: fan + keyboard backlight; coretemp: CPU temperature for mbpfan.
  boot.kernelModules = [ "kvm-intel" "applesmc" "coretemp" ]
    ++ lib.optional wl "wl";

  hardware.cpu.intel.updateMicrocode = true;
  hardware.enableRedistributableFirmware = true;
  nixpkgs.hostPlatform = lib.mkDefault "x86_64-linux";

  # ------------------------------------------------------------------ Wi-Fi
  # BCM4331 (14e4:4331). b43 has supported it since 3.2, and the QoS bug
  # that made it drop packets was fixed in 2024 ("wifi: b43: Disable QoS
  # for bcm4331"). Firmware 6.30.163.46 (the version the b43 docs give for
  # kernels 3.2+) has its HT-PHY files; NixOS's enableB43Firmware would
  # install the older 5.100.138 instead.
  hardware.firmware = lib.mkIf (!wl) [ pkgs.b43Firmware_6_30_163_46 ];
  boot.extraModulePackages = lib.optional wl config.boot.kernelPackages.broadcom_sta;
  boot.blacklistedKernelModules =
    if wl then [ "b43" "bcma" "ssb" "brcmsmac" "brcmfmac" ] else [ "wl" ];
  nixpkgs.config.allowInsecurePredicate = lib.mkIf wl
    (pkg: lib.getName pkg == "broadcom-sta");

  # ------------------------------------------------------------------ Audio
  # The CS4206 needs the mbp101 model quirk for the internal microphone
  # (speakers work without it). The tutor is voice-first, so it matters.
  boot.extraModprobeConfig = ''
    options snd_hda_intel model=mbp101
  '';

  # --------------------------------------------------------------- Graphics
  # No proprietary NVIDIA: the GT 650M (Kepler) is only covered by the
  # legacy 470 driver. Xorg uses the generic modesetting driver on whichever
  # GPU the firmware handed the panel to: i915 (Intel) or nouveau (NVIDIA).
  # docs/kidbook.md shows a one-time EFI variable that makes the firmware
  # boot on the Intel GPU (cooler, longer battery); then the service below
  # powers the NVIDIA chip off.
  services.xserver.videoDrivers = [ "modesetting" ];
  hardware.graphics = {
    enable = true;
    extraPackages = [ pkgs.intel-vaapi-driver ]; # Ivy Bridge video decode
  };

  systemd.services.dgpu-off = {
    description = "Power off the NVIDIA GPU when the Intel GPU drives the panel";
    wantedBy = [ "multi-user.target" ];
    after = [ "systemd-modules-load.service" "sys-kernel-debug.mount" ];
    unitConfig.ConditionPathExists = "/sys/kernel/debug/vgaswitcheroo/switch";
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
    };
    # Lines look like "0:IGD:+:Pwr:0000:00:02.0"; "+" marks the active GPU.
    script = ''
      sw=/sys/kernel/debug/vgaswitcheroo/switch
      if grep -q '^[0-9]*:IGD:+:' "$sw"; then
        echo OFF > "$sw"
        echo "Intel GPU active; NVIDIA powered off:"
      else
        echo "NVIDIA GPU drives the panel; leaving both on (see docs/kidbook.md):"
      fi
      cat "$sw"
    '';
  };

  # ------------------------------------------------------------- Mac bits
  # Fan curve from applesmc + coretemp (the stock SMC curve runs hot).
  services.mbpfan.enable = true;

  # The top row acts as media keys without fn (hid_apple's default), so
  # F1/F2 brightness and F10-F12 volume work as printed.

  # Trackpad: tap to click, two-finger scroll the Mac way.
  services.libinput = {
    enable = true;
    touchpad = {
      tapping = true;
      naturalScrolling = true;
      disableWhileTyping = true;
      clickMethod = "clickfinger";
    };
  };

  # Laptop power.
  services.tlp.enable = true;
  services.upower.enable = true;
  powerManagement.enable = true;
}
