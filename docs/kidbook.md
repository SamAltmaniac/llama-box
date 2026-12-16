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
| `modules/screen-time/` | daily allowance, screens-off time, wiggle breaks, wind-down ([Screen time](#screen-time)) |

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

## Screen time

Her minutes are counted and enforced on the Mac itself, by a root service she
can't stop (`modules/screen-time`). It keeps working when llama or the Wi-Fi
is down, saves her minutes every 30 seconds (a reboot or holding the power key
gives nothing back), and never lets the clock go backwards (changing the time
gives nothing back either). Defaults, all in `screenTime` in `settings.nix`:

| Setting | Default | |
|---|---|---|
| `minutes` | 60 weekdays, 90 at weekends | a day's screen time; idle time (10 min untouched) isn't counted |
| `morning` | 07:00 | nothing before this |
| `screensOff` | 18:30 weekdays, 19:00 at weekends | screens off for the night |
| `windDown` | 20 min | before screens-off the screen turns warmer and the countdown shows 🌙 |
| `warnings` | 10, 5, 1 min | a card under the top bar, a chime, and the tutor's voice |
| `breaks` | 5 min every 30 min | a wiggle break; not counted; 5 min away counts as one |
| `sleepAfter` | 10 min | on the "all done" page before the laptop sleeps |

**What she sees.** In the top bar, ☀️ and five blocks (like the volume bar)
for the day's time; in the last ten minutes a 🟡 for every minute left (🔴 for
the last two); 🌙 when screens-off comes first; 🤸 in a break; 🔓 when there's
no limit today. Tapping it says how long is left in the tutor's voice. When
time is up she hears "All done for today!" and gets a full-screen page with
ideas for what to do instead (😴 🧸 📚 🖍️ ⚽ 🧩); at screens-off it's a 🌙
"Goodnight!" page, and before the morning time a 🌅 "Too early!" one. Her apps
pause the moment the page appears and close a minute later. A wiggle break is
a 🤸 page with a pie that shrinks as the break runs out; her apps pause and
carry on where they were afterwards.

The voice lines come from Clock & Calendar on llama (`clockCalendar.enable`
there) in the tutor's Kokoro voice, fetched once and kept on the Mac, so they
work offline. Until they have been fetched she hears a chime only.

**Grown-ups.** Set a PIN once (4 to 8 digits):

```fish
ssh eric@kidbook sudo screen-time set-pin
```

Then, on her screen, tap the small grey **grown-ups** in the corner of the
"all done" page (or right-click the countdown in the top bar any time), type
the PIN, and pick **+15 minutes**, **+30**, **+1 hour**, **No limit today**,
**Limits back on** or **Stop for today**. Five wrong PINs lock the pad for ten
minutes. The same from llama (no password needed for `eric`):

```fish
ssh eric@kidbook screen-time                 # used, left, screens-off time
ssh eric@kidbook sudo screen-time add 15     # 15 more minutes from now
ssh eric@kidbook sudo screen-time pause      # no limits for the rest of today
ssh eric@kidbook sudo screen-time pause 2h   # ... or for 2 hours, or until 17:30
ssh eric@kidbook sudo screen-time resume     # limits back on
ssh eric@kidbook sudo screen-time stop       # done for today, now (dinner!)
ssh eric@kidbook screen-time week            # minutes per day, last 14 days
```

`add` gives minutes whatever is stopping her: the allowance, screens-off, the
morning time or a break. Changing the defaults needs a rebuild
([Updating it](#updating-it-from-llama)); a day's extras don't.

**If something's off:** `systemctl status screen-time` (the counter) and, as
her, `systemctl --user status screen-time-agent` (the pages and sounds). If
the clock was ever set far ahead by mistake, `sudo screen-time clock-reset`.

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
