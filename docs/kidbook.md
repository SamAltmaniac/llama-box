# kidbook: a child's laptop for the voice tutor

`nixosConfigurations.kidbook` turns a 2012 Retina MacBook Pro into a laptop for
a young child. It logs straight into a desktop that shows one app at a time and
has a tall clickable dock at the bottom. Its main job is the voice tutor on
llama (Open WebUI, served tailnet-only over HTTPS).

| File | What |
|---|---|
| `hosts/kidbook/settings.nix` | everything you edit: disk, tutor URL, accounts, browser lock, max volume, Wi-Fi driver |
| `hosts/kidbook/default.nix` | accounts, Wi-Fi, Tailscale, SSH, power key |
| `hosts/kidbook/hardware.nix` | MacBookPro10,1/10,2: Wi-Fi, mic quirk, GPU, fan, trackpad |
| `hosts/kidbook/installer.nix` | an installer USB whose Wi-Fi works on the Mac |
| `modules/kid-desktop/` | XMonad, the dock, Firefox lock-down, apps |

## What she gets

- **Auto-login**, no password, no admin rights.
- **The dock** (bottom, LaserWave colours, Andika, a typeface made for children
  learning to read): picture-and-word buttons **🦉 Tutor**, **📖 Stories** (the tutor's
  `storytime` preset, from the story-time PR), **🎨 Paint** (Tux
  Paint), **✏️ Sketch** and **🧩 Games** (GCompris). Clicking one brings that app up, starting
  it if needed. On the right: 🔉 / 🔊 volume with a five-block bar, 🔅 / 🔆
  brightness with a bar, battery, and the time. "🚫 no wifi" appears only when
  the Wi-Fi is down.
- **✏️ Sketch**, a plain drawing book for a Wacom pen (or the trackpad). See
  [Sketch and the Wacom tablet](#sketch-and-the-wacom-tablet).
- **One app fills the screen.** No borders, tiling or workspaces. The tutor
  opens at login.
- **Keys that do nothing harmful.** All XMonad keys and mouse bindings are
  replaced. Only the volume, brightness and keyboard-light keys work. Ctrl+Alt+F1–F7
  and Ctrl+Alt+Backspace are off. A tap on the power key is ignored (holding it
  still forces power-off). Closing the lid suspends.
- **Firefox locked to the tutor** (`browser.lockToTutor`). The microphone and
  sound autoplay are pre-allowed for the tutor only, so voice chat and
  read-aloud never show a permission prompt. Camera, location and
  notifications are blocked. Private windows, add-ons, about:config and dev
  tools are off. Other sites can be added in `browser.allowedSites`. These
  policies apply to every account on the laptop.
- **Volume cap**: `maxVolume` (default 1.0; lower it for headphones).
- Brightness never goes below 10%, so the screen can't be turned black.

**Grown-up keys:** hold **Cmd+Ctrl+Alt** and press **Return** (terminal),
**c** (close window) or **q** (restart XMonad). The terminal runs as the
child; use `su - eric` in it for the parent account.

## 1. Build the installer USB (on llama)

The stock NixOS ISO has no firmware for the Mac's Broadcom Wi-Fi, and the Mac
has no Ethernet port. This flake builds one that does:

```fish
cd ~/llama-box
nix build .#kidbook-installer
lsblk -o NAME,SIZE,MODEL,TRAN      # find the USB stick: TRAN = usb
```

Check the name twice: sda–sdd on llama are the model RAID. Then, with the
stick's name in place of `sdX`:

```fish
sudo dd if=(ls result/iso/*.iso) of=/dev/sdX bs=4M status=progress oflag=sync
```

(No spare stick? Any NixOS 26.11 minimal ISO works too, with Wi-Fi replaced by
USB tethering from a phone or a Thunderbolt Ethernet adapter.)

## 2. Install (on the Mac)

**This erases the Mac's disk, macOS included.**

1. Plug in the stick, power on holding **Option (⌥)**, pick **EFI Boot**.
2. Join Wi-Fi: `sudo nmtui` → *Activate a connection*.
3. Get the repo and set it up. The installer's shell is bash; these lines work
   in bash and fish alike.

```sh
git clone https://github.com/SamAltmaniac/llama-box /tmp/llama-box
cd /tmp/llama-box
ls -l /dev/disk/by-id/              # the internal SSD (ata-APPLE_SSD_...)
nano hosts/kidbook/settings.nix
```

   Set `disk`, `tutorUrl` (put your tailnet name in place of CHANGE-ME;
   `tailscale status --json | jq -r .MagicDNSSuffix` on llama prints it), and
   llama's public key in `parent.sshKeys` (`cat ~/.ssh/id_ed25519.pub` on
   llama). Then `git add -A` (flakes only see tracked files).

4. Partition, install, carry the Wi-Fi over, reboot:

```sh
sudo nix --extra-experimental-features 'nix-command flakes' \
  run github:nix-community/disko/latest -- \
  --mode destroy,format,mount --flake .#kidbook
sudo nixos-install --flake .#kidbook --no-root-passwd
sudo mkdir -p /mnt/etc/NetworkManager/system-connections
sudo cp /etc/NetworkManager/system-connections/* /mnt/etc/NetworkManager/system-connections/
sudo cp -a /tmp/llama-box /mnt/home/llama-box
sudo reboot
```

Pull the stick when the screen goes dark. It boots straight into her desktop.
The tutor shows an error until Tailscale is up (next step).

## 3. First boot (once)

From llama, find the Mac's address on your router or with Cmd+Ctrl+Alt+Return
→ `ip -br a`, then:

```fish
ssh eric@<mac-ip>
passwd                       # replace "changeme"
sudo tailscale up            # open the printed link and approve the Mac
sudo mv /home/llama-box ~/llama-box; and sudo chown -R eric: ~/llama-box
```

Then on the Mac click **🦉 Tutor** (or wait for it to retry). Sign her in to
Open WebUI once; Firefox keeps the session.

**Check the microphone** in the grown-up terminal (it runs as her, where the
sound server is):

```sh
pw-record --rate 16000 /tmp/mic.wav     # speak, then Ctrl+C
pw-play /tmp/mic.wav
```

If it's silent, `wpctl status` should list an "Internal Mic" source. If not,
the `model=mbp101` quirk in `hardware.nix` is the place to look.

### Optional: run on the Intel GPU (15-inch only)

The 15-inch has an NVIDIA GT 650M as well as Intel graphics. Apple's firmware
gives the screen to whichever GPU was last chosen, often the NVIDIA one. The
config works on either GPU, using the generic modesetting driver. On Intel the
laptop runs cooler and the battery lasts longer, and the `dgpu-off` service
switches the NVIDIA chip off. Check:

```fish
sudo cat /sys/kernel/debug/vgaswitcheroo/switch
```

`IGD:+` means Intel is already in charge. If you see `DIS:+`, set the firmware's
GPU preference (the same EFI variable the `gpu-switch` tool writes) and reboot:

```fish
set v /sys/firmware/efi/efivars/gpu-power-prefs-fa4ce28d-b62f-4c99-9cc3-6815686e30f9
test -e $v; and sudo chattr -i $v
printf '\x07\x00\x00\x00\x01\x00\x00\x00' | sudo tee $v >/dev/null
sudo reboot
```

After the reboot, `systemctl status dgpu-off` says "NVIDIA powered off". This
hasn't been tried on this Mac. If the screen stays black, power on holding
**Cmd+Option+P+R** until the second chime: that resets NVRAM and the firmware
goes back to its default GPU.

## Updating it (from llama)

Edit, commit, then build on llama and push to the Mac over Tailscale (needs
llama's key in `parent.sshKeys`):

```fish
cd ~/llama-box
nixos-rebuild switch --flake .#kidbook --target-host eric@kidbook --sudo --ask-sudo-password
```

## Sketch and the Wacom tablet

**✏️ Sketch** opens a white page with a row of big buttons along the top:
eight colours, three pen sizes, a rubber, undo, ◀ page ▶ and a new page. With
a Wacom pen, pressing harder draws a thicker line and the pen's rubber end
rubs out. There is nothing to save or name: each page is written by itself to
`~/Pictures/Sketchbook/page-<date>_<time>.png` a few seconds after each line,
and when the page is turned or the app closes. It opens at her newest page.

Why not just Tux Paint? Tux Paint is a busy toy box (stamps, magic tools,
sounds), draws one fixed width whatever the pen pressure, and saving and
opening go through its own picture chooser. Sketch is the plain pencil and
paper next to it. It's a small Python/GTK 3 app in
`modules/kid-desktop/sketchbook/` and needs no OpenGL.

The tablet uses the Wacom X driver (`services.xserver.wacom.enable`), which
covers every Intuos. Plug it in any time; no setup. Check what it is:

```fish
lsusb | grep -i wacom          # e.g. 056a:0374 = Intuos S (CTL-4100)
xsetwacom --list devices       # in the grown-up terminal
```

Intuos "Pen & Touch" models also act as a big trackpad, which moves the
pointer under her hand while she draws, so touch is off. Set
`tablet.touch = true` in `settings.nix` to keep it.

Copy her drawings to llama:

```fish
rsync -a eric@kidbook:/home/kid/Pictures/Sketchbook/ ~/Pictures/kidbook-sketches/
```

(`eric` can read `/home/kid` only with sudo; if rsync says permission denied,
run `sudo chmod o+rx /home/kid /home/kid/Pictures /home/kid/Pictures/Sketchbook`
on the Mac once.)

## Changing things

- **Dock buttons, colours, sizes:** `dockrc` and `button` in
  `modules/kid-desktop/default.nix`. With four app buttons the dock fills
  the 15-inch (2880 px). On a 13-inch (2560 px) the clock gets cut off, so
  drop a button there.
- **Apps behind the buttons:** `kid-open` in the same file. Raising works by
  window class via `wmctrl`.
- **Keys:** `modules/kid-desktop/xmonad.hs`.
- **Let her browse more:** `browser.allowedSites`, or `browser.lockToTutor = false`.
- **Wi-Fi drops:** set `wifiDriver = "wl"` (Broadcom's closed driver). It is
  flagged insecure in nixpkgs (CVE-2019-9501/9502), so try `b43` first.
