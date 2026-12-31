# laptop: the coding laptop

A second host in this flake for the Dell Precision 5680 (13th-gen Intel H,
RTX 2000 Ada 8 GB, 32 GB). It runs llama's desktop: XMonad, Xmobar, Rofi,
Ghostty, Firefox, Brave, Thunar, VLC, Zathura, Emacs, Neovim, Zed, Yazi, fish,
and the same agent CLIs. On top of that it has what a laptop needs: Wi-Fi,
sound, brightness keys, lid and screen lock, external monitors, battery.

| File | What |
|---|---|
| `hosts/laptop/settings.nix` | everything to edit: disk, boot loader, GPU bus IDs, DPI |
| `hosts/laptop/hardware-configuration.nix` | an existing install's partitions (you copy it in) |
| `hosts/laptop/default.nix` | network, users, sound, lock, touchpad, monitors |
| `hosts/laptop/hardware.nix` | Intel graphics + NVIDIA PRIME offload, power, webcam |
| `hosts/laptop/disko.nix` | fresh installs only: ESP, swap, LUKS-encrypted ext4 root |
| `modules/desktop/` | the desktop, shared with llama (from the [desktop-config](https://github.com/SamAltmaniac/desktop-config) repo) |

The user account, time zone, weather and agent list come from the top-level
`settings.nix`, so both machines stay the same. Change them there.

## Graphics

The Intel GPU drives the screen. The RTX card sleeps until something uses it,
which saves a lot of battery. Run one program on it with
`nvidia-offload <program>`. CUDA programs wake it by themselves. Xmobar shows
`gpu off` while it sleeps and its usage while it is awake.

## The bar

From the left: workspaces and window title, then `llama` (green when
llama-server on llama answers over Tailscale), GPU, CPU, temperature, memory,
volume, brightness, Wi-Fi (click it for `nmtui`), battery, weather, date, and
`⏻`. Click `⏻` (or press Super+Shift+Escape) for lock, log out, suspend,
reboot or shut down. The last three ask again first.

## Keys added to llama's set

| Keys | Does |
|---|---|
| Super+Shift+f | Brave |
| Super+o | Thunar |
| Super+Ctrl+l | lock the screen |
| Super+Shift+Escape | power menu |
| Super+Shift+m | re-detect monitors (autorandr) |
| volume, mute, mic mute, brightness keys | what they say |

The screen also locks on suspend and after 10 minutes idle. Closing the lid
suspends, unless an external monitor is plugged in.

## Switch an existing install (nothing wiped)

If the laptop already runs NixOS, it can switch to this config in place.
Its partitions, files, home folder and password stay as they are. This is the
default: `disk = null` in `hosts/laptop/settings.nix`.

Commands are for fish. Run them on the laptop.

1. **Get the repo.**

   ```fish
   git clone https://github.com/SamAltmaniac/llama-box ~/llama-box
   cd ~/llama-box
   ```

2. **Copy in the current disk layout.** NixOS wrote it at install time.

   ```fish
   cp /etc/nixos/hardware-configuration.nix hosts/laptop/
   git add hosts/laptop/hardware-configuration.nix
   ```

   It holds partition UUIDs only, nothing secret, so it is fine to commit.

3. **Read three things off the current system** and put them in
   `hosts/laptop/settings.nix`:

   ```fish
   grep -rh 'boot.loader\|stateVersion' /etc/nixos/   # boot loader + stateVersion
   findmnt -n -o TARGET -t vfat                        # EFI partition: /boot or /boot/efi
   lspci -D | grep -Ei 'vga|3d'                        # GPU bus IDs
   ```

   - `boot.loader`: `"grub"` if the output mentions `grub.enable = true`,
     otherwise `"systemd-boot"`.
   - `boot.efiMountPoint`: what `findmnt` printed.
   - `stateVersion`: copy the exact string (e.g. `"25.05"`). Don't raise it.
   - `gpu`: lspci prints hex (`0000:01:00.0`), the setting wants decimal
     (`PCI:1:0:0`).

   The user account is `user.name` in the top-level `settings.nix`
   (`eric`). If your login on the laptop has a different name, change it
   there, or the switch makes a second, empty account.

4. **Build first, then switch at the next boot.** The build alone checks
   everything without touching the running system. `boot` instead of `switch`
   avoids swapping the graphics driver under a running X session.

   ```fish
   git add -A
   nixos-rebuild build --flake .#laptop --option experimental-features 'nix-command flakes'
   sudo nixos-rebuild boot --flake .#laptop --option experimental-features 'nix-command flakes'
   reboot
   ```

   The `--option` part is only needed if flakes aren't enabled yet. After
   this, they are.

If anything is wrong after the reboot, pick the previous generation in the
boot menu. Every earlier configuration is still there.

Then `sudo tailscale up` once, as in step 5 below.

## Fresh install (wipes the disk)

This WIPES the disk named in `settings.disk`. Copy anything you want to keep
off the laptop first. Set `disk` to the disk's `/dev/disk/by-id/...` path
(it is `null` for the in-place switch above).

1. **BIOS (F2 at the Dell logo).** Turn **Secure Boot** off. Under
   *Storage*, set **AHCI/NVMe** instead of *RAID On* if you can. (If you
   can't, the `vmd` module in `hardware.nix` still finds the disk.)
2. **Boot the NixOS 26.11 graphical ISO** from USB (F12 for the boot menu)
   and join Wi-Fi from its network menu. The Intel Wi-Fi works in the
   installer.
3. **Collect the IDs** in a terminal:

   ```sh
   sudo -i
   nix-shell -p git pciutils
   git clone https://github.com/SamAltmaniac/llama-box /tmp/llama-box
   cd /tmp/llama-box
   ls -l /dev/disk/by-id/ | grep nvme    # install disk (not the -part ones)
   lspci -D | grep -Ei 'vga|3d'         # Intel and NVIDIA bus IDs
   ```

   In `hosts/laptop/settings.nix`, set `disk`, and check `gpu`: lspci shows
   hex (`0000:01:00.0`), the setting wants decimal (`PCI:1:0:0`). Set `dpi`
   to 192 if it's the OLED model. Then `git add -A` (flakes only see tracked
   files).

4. **Install.** Disko asks for the disk-encryption passphrase.

   ```sh
   nix --extra-experimental-features 'nix-command flakes' \
     run github:nix-community/disko/latest -- \
     --mode destroy,format,mount --flake .#laptop
   mkdir -p /mnt/tmp && export TMPDIR=/mnt/tmp
   nixos-install --flake .#laptop --no-root-passwd
   cp -a /tmp/llama-box /mnt/home/llama-box
   reboot
   ```

   Nothing here is compiled with CUDA, so it is mostly downloads (the NVIDIA
   driver modules are built locally, a few minutes).

5. **After first boot**, log in as your user (password `changeme`), then:

   ```sh
   passwd
   sudo tailscale up        # prints a login link
   ```

   Wi-Fi: `nmtui`, or click the Wi-Fi part of the bar.

## Day to day

From the checkout on the laptop:

```sh
sudo nixos-rebuild switch --flake ~/llama-box#laptop
```

Firmware and BIOS updates come from Dell through LVFS:
`fwupdmgr refresh && fwupdmgr update`.

## Known gaps

- **Webcam.** The 5680's camera is an Intel IPU6 MIPI sensor. Linux needs an
  extra driver stack for it, and it doesn't work reliably. `webcam = true` in
  settings turns on NixOS's IPU6 support (`ipu6ep`) to try it.
- **No hibernation** on a fresh install: swap gets a fresh random key each
  boot. An existing install keeps whatever swap it had.
- **Fingerprint reader** is not set up.
