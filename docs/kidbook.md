# kidbook: a child's laptop for the voice tutor

`nixosConfigurations.kidbook` turns a 2012 Retina MacBook Pro into a laptop for
a young child. It logs straight into a desktop that shows one app at a time and
has a tall clickable dock at the bottom. Its main job is the voice tutor on
llama (Open WebUI, served tailnet-only over HTTPS).

| File | What |
|---|---|
| `hosts/kidbook/settings.nix` | everything you edit: disk, tutor URL, accounts, browser lock, max volume, Wi-Fi driver |
| `hosts/kidbook/default.nix` | accounts, Wi-Fi, Tailscale, SSH, power key |
| `hosts/kidbook/hardware.nix` | MacBookPro10,1/10,2: Wi-Fi, mic quirk, fan, trackpad |
| `hosts/kidbook/intel-gpu.nix` | Intel graphics only: NVIDIA blacklisted, firmware set to boot on Intel |
| `hosts/kidbook/installer.nix` | an installer USB whose Wi-Fi works on the Mac |
| `modules/kid-desktop/` | XMonad, the dock, Firefox lock-down, apps |

## What she gets

- **Auto-login**, no password, no admin rights.
- **The dock** (bottom, LaserWave colours, Andika, a typeface made for children
  learning to read): one picture-and-word button for everything made for her:
  **🦉 Tutor**, **📖 Stories**, **🔢 Maths**, **📔 Diary** (tutor modes on llama),
  **🎨 Paint** (Tux Paint), **🧩 Games** (GCompris) and **✏️ Sketch** (see
  [Sketch and the Wacom tablet](#sketch-and-the-wacom-tablet)). Clicking one brings it
  up. The tutor modes share one Firefox window, and a button loads its page
  there, so she never sees tabs.
- **The top bar** (slim): the day and time, which is also a button that opens
  the clock and calendar app on llama, plus 🔉 / 🔊 volume and 🔅 / 🔆
  brightness with five-block bars, and the battery. "🚫 no wifi" appears only
  when the Wi-Fi is down.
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

### Graphics: Intel only

The 15-inch's NVIDIA GT 650M is the faulty part, so it is never used. The
nouveau and nvidia drivers are blacklisted on the installer and on the
installed system. Apple's firmware is also told to boot on the Intel GPU: the
`intel-gpu-pref` unit writes the `gpu-power-prefs` EFI variable (the one that
macOS `nvram` and the gpu-switch tool use) whenever it is missing or wrong. The
installer USB already does this when it boots, so the installed system comes
up on Intel the first time. Check it with:

```fish
systemctl status intel-gpu-pref     # "firmware already boots on the Intel GPU"
```

An NVRAM reset (Cmd+Option+P+R) clears the variable. The next boot can then
show a black screen while the unit writes it back. **Just restart once.**

If the installer's screen is garbled before it gets that far, the firmware
itself is still using the faulty chip. In that case set the variable from
macOS or from macOS Recovery (Cmd+R → Utilities → Terminal) before installing:

```sh
nvram fa4ce28d-b62f-4c99-9cc3-6815686e30f9:gpu-power-prefs=%01%00%00%00
```

(Run it with `sudo` in normal macOS.) The installer runs on the firmware's
framebuffer with no GPU driver loaded, so its console works on either chip.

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

The **speech bubble with a star** is Show and Tell: it saves the page and
opens the tutor's Show and Tell mode, where she tells the tutor about her
picture and it goes in her diary on llama (README, "Show and Tell"). The
picture travels through `kid-remote`, which can read this folder but not
change it. `showAndTell = false;` in `settings.nix` hides the button.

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

- **Add a button:** one entry in `dockApps` in
  `modules/kid-desktop/default.nix`. It holds the id (`kid-open <id>`), the
  emoji, the word, a colour, and how to open it: `web URL` for a page on llama,
  or `raise CLASS || exec CMD` for an app. With six buttons the dock leaves
  room for about two more on the 15-inch and one on a 13-inch.
- **Keys:** `modules/kid-desktop/xmonad.hs`.
- **Let her browse more:** `browser.allowedSites`, or `browser.lockToTutor = false`.
- **Wi-Fi drops:** set `wifiDriver = "wl"` (Broadcom's closed driver). It is
  flagged insecure in nixpkgs (CVE-2019-9501/9502), so try `b43` first.
