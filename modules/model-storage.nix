# Optional: model storage on a striped (RAID 0) array of SATA SSDs.
# Two SATA SSDs read about twice as fast as one (~1 GB/s), which helps loading
# and any expert streaming that spills to disk. Losing a drive loses the array,
# which is fine for model files: they re-download.
#
# The array is created once by hand (see README, "Model storage"), then
# enabled with settings.llm.modelArray = true. It is assembled by udev and
# mounted at settings.llm.modelDir; "nofail" keeps the system booting if
# it's missing.
{ config, lib, pkgs, settings, ... }:
let
  llm = settings.llm;
in
lib.mkIf (llm.modelArray or false) {
  boot.swraid = {
    enable = true;
    # mdmon needs a notification target; mail goes nowhere on this box.
    mdadmConf = ''
      MAILADDR root
    '';
  };

  fileSystems.${llm.modelDir} = {
    device = "/dev/disk/by-label/models";
    fsType = "ext4";
    options = [ "noatime" "nofail" "x-systemd.device-timeout=30s" ];
  };

  environment.systemPackages = [ pkgs.mdadm ];
}
