# laptop: Mustafa's coding laptop (Dell Precision 5680, RTX 2000 Ada 8 GB),
# running the same desktop as llama (modules/desktop). Edit before
# installing; see docs/laptop.md. This repo is public: no passwords, keys
# or tokens here.
let
  # The user account, time zone, Xmobar weather and agent CLIs are shared
  # with llama: change them in the top-level settings.nix and both hosts
  # follow.
  shared = import ../../settings.nix;
in
{
  # Also the flake output's name: `nixos-rebuild switch --flake .#laptop`.
  hostName = "laptop";

  inherit (shared) timeZone user weather agents;

  # null = keep the laptop's current NixOS install and its partitions: the
  # disks come from hosts/laptop/hardware-configuration.nix, a copy of the
  # laptop's /etc/nixos/hardware-configuration.nix (docs/laptop.md,
  # "Switch an existing install"). Nothing is wiped.
  # Or a fresh install that WIPES the disk: its /dev/disk/by-id/... path
  # (`ls -l /dev/disk/by-id/ | grep nvme`), laid out by disko.nix.
  disk = null;

  # Fresh installs only (disk != null). true = the root filesystem is
  # LUKS-encrypted; you type the passphrase at every boot. Swap always gets
  # a fresh random key per boot, so there is no hibernation.
  encrypt = true;
  swapSize = "16G";

  # Boot loader. On an existing install, keep the one it already uses:
  # `grep -r boot.loader /etc/nixos/` shows it.
  #   loader        "systemd-boot" or "grub" (GRUB in EFI mode)
  #   efiMountPoint where the EFI partition is mounted: "/boot", or
  #                 "/boot/efi" on many older installs (`findmnt -n -o
  #                 TARGET -t vfat` prints it)
  boot = {
    loader = "systemd-boot";
    efiMountPoint = "/boot";
  };

  # The NixOS release this machine was FIRST installed with. Never raise it
  # on an existing install: copy it from the laptop's
  # /etc/nixos/configuration.nix (`grep stateVersion /etc/nixos/*.nix`).
  stateVersion = "26.11";

  # PRIME offload: the Intel GPU drives the screen, the RTX 2000 Ada sleeps
  # until something asks for it (`nvidia-offload <program>`, or CUDA).
  # Check both with `lspci -D | grep -Ei 'vga|3d'` and convert the hex bus
  # numbers to decimal, e.g. 0000:01:00.0 -> "PCI:1:0:0".
  # These two are the usual values on Raptor Lake laptops.
  gpu = {
    intelBusId = "PCI:0:2:0";
    nvidiaBusId = "PCI:1:0:0";
  };

  # The 5680's webcam is an Intel IPU6 MIPI camera, which needs an extra
  # out-of-tree driver stack on Linux and has broken on NixOS upgrades
  # before. Off until you want to try it.
  webcam = false;

  desktop = {
    # Battery, Wi-Fi, volume and brightness in Xmobar.
    laptop = true;

    # 96 = no scaling. The 16" FHD+ panel (1920x1200) is fine at 96-120;
    # the OLED (3840x2400) wants 192.
    dpi = 96;

    # Xmobar's llm dot shows whether llama-server on llama answers, over
    # Tailscale (MagicDNS name "llama"). null hides it.
    remoteLlm = {
      name = "llama";
      url = "http://llama:8080";
    };
  };
}
