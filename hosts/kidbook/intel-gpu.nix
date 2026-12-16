# Intel graphics only. The 15-inch Retina's NVIDIA GT 650M is faulty (the
# well-known failure on these Macs), so it must never be used:
#   - no NVIDIA driver is ever loaded (nouveau and nvidia blacklisted)
#   - Apple's firmware is told to boot on the Intel GPU, through the same
#     EFI variable macOS's `nvram ... gpu-power-prefs` and the gpu-switch
#     tool write. The firmware then hands the panel to Intel at power-on.
#
# The `intel-gpu-pref` unit checks the variable at every boot and rewrites
# it if it is missing or wrong (an NVRAM reset, Cmd+Option+P+R, clears it).
# A rewrite only takes effect at the next power-on, so after an NVRAM reset
# the screen may stay black for one boot: just restart.
#
# Imported by hosts/kidbook (installed system) and installer.nix.
{ lib, pkgs, ... }:
let
  # attributes NV+BS+RT (07 00 00 00), then the value 1 = integrated GPU.
  var = "/sys/firmware/efi/efivars/gpu-power-prefs-fa4ce28d-b62f-4c99-9cc3-6815686e30f9";

  useIntelGpu = pkgs.writeShellScriptBin "use-intel-gpu" ''
    set -u
    var=${var}
    want="07 00 00 00 01 00 00 00"
    have=$(${pkgs.coreutils}/bin/od -An -tx1 "$var" 2>/dev/null | ${pkgs.coreutils}/bin/tr -s ' ' | ${pkgs.gnused}/bin/sed 's/^ //; s/ $//')
    if [ "$have" = "$want" ]; then
      echo "use-intel-gpu: firmware already boots on the Intel GPU."
      exit 0
    fi
    if [ ! -d /sys/firmware/efi/efivars ]; then
      echo "use-intel-gpu: no EFI variables (not booted via EFI?)" >&2
      exit 1
    fi
    echo "use-intel-gpu: gpu-power-prefs was '$have'; setting it to Intel."
    [ -e "$var" ] && ${pkgs.e2fsprogs}/bin/chattr -i "$var"
    printf '\x07\x00\x00\x00\x01\x00\x00\x00' > "$var"
    echo "use-intel-gpu: done. It takes effect at the next power-on: restart."
  '';
in
{
  boot.blacklistedKernelModules = [
    "nouveau" "nvidia" "nvidia_drm" "nvidia_modeset" "nvidiafb"
  ];
  boot.kernelParams = [ "nouveau.modeset=0" ];

  environment.systemPackages = [ useIntelGpu ];

  systemd.services.intel-gpu-pref = {
    description = "Make Apple firmware boot on the Intel GPU (never the NVIDIA one)";
    wantedBy = [ "multi-user.target" ];
    unitConfig.ConditionPathIsDirectory = "/sys/firmware/efi/efivars";
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = "${useIntelGpu}/bin/use-intel-gpu";
    };
  };
}
