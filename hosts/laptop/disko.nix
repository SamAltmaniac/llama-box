# One NVMe drive: EFI system partition, swap with a random key per boot,
# and an ext4 root that is LUKS-encrypted when settings.encrypt is true.
{ lib, settings, ... }:
let
  rootFs = {
    type = "filesystem";
    format = "ext4";
    mountpoint = "/";
  };
in
{
  disko.devices.disk.main = {
    type = "disk";
    device = settings.disk;
    content = {
      type = "gpt";
      partitions = {
        ESP = {
          size = "1G";
          type = "EF00";
          content = {
            type = "filesystem";
            format = "vfat";
            mountpoint = "/boot";
            mountOptions = [ "umask=0077" ];
          };
        };
        swap = {
          size = settings.swapSize;
          content = {
            type = "swap";
            randomEncryption = true;
          };
        };
        root = {
          size = "100%";
          content =
            if settings.encrypt then {
              type = "luks";
              name = "cryptroot";
              # TRIM through LUKS keeps the NVMe fast; it reveals which
              # blocks are free, which is the usual trade-off on laptops.
              settings.allowDiscards = true;
              content = rootFs;
            } else rootFs;
        };
      };
    };
  };
}
