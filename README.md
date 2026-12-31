# llama-box

NixOS 26.11 flake for the LLM box: an **RTX 5070** that also drives the display, plus an **RTX 5060 Ti 16 GB**. Both run on NVIDIA's open driver. llama.cpp splits models across their 28 GB of VRAM and keeps whatever doesn't fit in system RAM.

## Hardware

| | RTX 5070 | RTX 5060 Ti |
|---|---|---|
| VRAM | 12 GB, minus ~0.5–1 GB for the desktop | 16 GB |
| Role | display + compute | compute |
| Slot | the x16 slot, with the monitor cable | any other slot; a riser is fine |
| Used by llama.cpp | first | second |

Both cards are Blackwell (`sm_120`). That means one driver (`production`, open modules) and one CUDA build.

**Card names and order.** `nvidia-smi` numbers cards in PCI bus order, and the x16 slot often has a *higher* bus number than the other slots, so the 5070 can be index 1. llama-server runs with `CUDA_DEVICE_ORDER=PCI_BUS_ID`, so its `CUDA0`, `CUDA1`… are the same as `nvidia-smi`'s indices. `settings.llm.devices` sets the order llama.cpp uses them in (`--device`). Put the card on the fastest link first: when experts are kept in RAM, prompt processing copies them to the first card for every batch. Check which is which with:

```sh
nvidia-smi --query-gpu=index,name,pci.bus_id,pcie.link.width.current --format=csv
```

The card with the widest link (`16` in the x16 slot; a riser shows `1`) should be first in `devices`. Use the *current* width: `pcie.link.width.max` reports what the card supports, not the slot.

**How models are placed.** llama-server runs with `--fit on`. At start it measures each card's free VRAM and spreads the layers over both cards, leaving 1 GB spare on each. If the model is still too big, it keeps the MoE expert weights of some layers in RAM, where the CPU runs them.

Qwen4's n-gram embedding table (`per_layer_token_embd`, roughly 13–18 GB at Q5, an estimate) stays in host RAM regardless. llama.cpp keeps input-layer tensors on the CPU and memory-maps them, so rows page in only as tokens use them, and the lookup costs almost nothing.

## Layout

```
flake.nix               inputs: nixpkgs 26.11, disko, llama.cpp, desktop-config
settings.nix            ← everything machine-specific; edit this
hosts/llama/            boot, NVIDIA driver, GPU power caps, network, users
modules/llama-server.nix  model download + llama-server unit
modules/engine.nix        which engine the tutor and other apps use (Basalt or llama-server)
modules/desktop/        passes settings to the desktop repo (github.com/SamAltmaniac/desktop-config), which also installs the coding-agent CLIs; shared by llama and laptop
modules/remote-access.nix  Tailscale + Funnel/serve for llama-server and Grafana
modules/monitoring/     Prometheus, GPU/node exporters, Grafana + dashboard
modules/model-storage.nix  optional RAID 0 SATA SSD array for /opt/models
modules/tutor/          Open WebUI "Learning Buddy" for a child, with local speech
modules/maths/          "Maths Time": a maths game next to the tutor, checked by code
modules/journal/        "My Diary" next to the tutor, and the `diary` command
modules/learning-note/  your weekly note on her week (admin-only "Weekly Note" + `learning-note`)
hosts/laptop/           the coding laptop (Dell Precision 5680): llama's desktop + laptop bits; see docs/laptop.md
modules/opencode.nix    OpenCode 2 agent server on the local model, for the phone app
hosts/kidbook/           a child's laptop (2012 Retina MacBook Pro) for the voice tutor
modules/kid-desktop/     its XMonad + clickable dock + locked Firefox; see docs/kidbook.md
```

## 0. BIOS / UEFI

- **Above 4G Decoding** on, **CSM** off (UEFI boot)
- Monitor cable on the **5070**

No virtualisation or IOMMU settings are needed. The config assumes an AMD CPU (AMD microcode, `kvm-amd`). On Intel, see `hosts/llama/hardware.nix`.

## 1. Boot the installer and collect IDs

Boot the NixOS 26.11 minimal ISO, then:

```sh
sudo -i
nix-shell -p git pciutils
git clone https://github.com/SamAltmaniac/llama-box /tmp/llama-box
cd /tmp/llama-box

lspci -nn | grep -i nvidia       # both cards should be listed
ls -l /dev/disk/by-id/           # install disk
```

Edit `settings.nix`:
- `disk`: the `/dev/disk/by-id/...` path
- `user.sshKeys`, `user.name`
- `llm.model`: which model to run, from the profiles in `llm.models`. The default is `qwen4-35b`. See *Switching models* below.

Flakes only see tracked files, so run `git add -A` after editing.

> **This repo is public.** Everything in `settings.nix` is published when you push. That includes the disk ID, GPU bus IDs and your SSH *public* keys, which is fine. Never put private keys, tokens or real passwords in it. `initialPassword` is only a first-boot placeholder, so change it with `passwd`.

## 2. Install

```sh
cd /tmp/llama-box
nix --extra-experimental-features 'nix-command flakes' flake lock

# Partition + format + mount (WIPES settings.disk)
nix --extra-experimental-features 'nix-command flakes' \
  run github:nix-community/disko/latest -- \
  --mode destroy,format,mount --flake .#llama

# Build on disk, not in the live USB's RAM-backed /tmp
mkdir -p /mnt/tmp && export TMPDIR=/mnt/tmp

nixos-install --flake .#llama --no-root-passwd --max-jobs 1
cp -a /tmp/llama-box /mnt/home/llama-box   # keep the checkout, incl. .git
reboot
```

### Build time

Expect about **1–1½ hours** on a 4-core/8-thread desktop CPU. That's an estimate, not a measured run. Nothing unfree comes from the NixOS binary cache, and the custom CUDA targets mean llama.cpp is always compiled locally:

| Step | Compiled or downloaded | Rough time |
|---|---|---|
| llama.cpp (CUDA 13, sm_120, + web UI) | compiled: hundreds of CUDA kernel files | 40–75 min |
| NVIDIA kernel modules (620 open) | compiled | ~5–10 min |
| CUDA toolkit 13.x | downloaded from NVIDIA, then patched (several GB) | ~5–10 min |
| Everything else (kernel, XMonad…) | binary cache | a few min |

The model download happens separately at first boot (`llama-model-fetch`). Q5_K_XL is about 43 GB, roughly an hour at 100 Mbps.

### Install tips

- **Keep build files off the RAM disk.** The installer's `/tmp` lives in RAM, and a CUDA build tree can fill it and fail partway. `TMPDIR=/mnt/tmp` (above) puts it on the target disk.
- **Build one derivation at a time.** The llama.cpp CUDA build already uses every core, and each nvcc process can take 1–2 GB of RAM. If Nix runs other builds alongside it, 32 GB can run out. `--max-jobs 1` builds one thing at a time, each using all cores. Use the same flag on later `nixos-rebuild` runs that rebuild llama.cpp.
- **Optional: get a working system first.** In `hosts/llama/default.nix`, comment out `../../modules/llama-server.nix`. Install and reboot into a working system in about 20–30 minutes. Then restore them and run `nixos-rebuild switch --flake .#llama --sudo --max-jobs 1`. The long CUDA build then runs with the machine already usable, and you can resume if anything fails.

## 3. After first boot

```sh
sudo mv /home/llama-box ~/llama-box && sudo chown -R $USER: ~/llama-box
cd ~/llama-box
passwd
# Pushing needs SSH (or a token); cloning/pulling doesn't, since the repo is public.
git remote set-url origin git@github.com:SamAltmaniac/llama-box.git
git add -A && git commit -m "llama: settings + flake.lock" && git push
```

From now on, edit, commit, then rebuild:

```sh
nixos-rebuild switch --flake ~/llama-box#llama --sudo
```

Or rebuild straight from GitHub, with no checkout or token needed:

```sh
nixos-rebuild switch --flake github:SamAltmaniac/llama-box#llama --sudo
```

Only do this once your real `settings.nix` (disk, keys) has been pushed. Otherwise it builds with the placeholders.

### Pulling updates onto the machine

When the repo has new commits, such as a config change made elsewhere:

```sh
cd ~/llama-box

# 1. Commit your local settings first, so the pull can merge around them
git add -A && git commit -m "llama: local settings"   # skip if nothing changed

# 2. Get the new commits (rebase keeps your settings commit on top)
git pull --rebase

# 3. Build and activate. --max-jobs 1 only matters if llama.cpp rebuilds.
nixos-rebuild switch --flake .#llama --sudo --max-jobs 1

# 4. Push your settings commit too, if this box has push access
git push
```

If something breaks, `sudo nixos-rebuild switch --rollback` goes back to the previous generation. You can also pick an older generation from the boot menu.

### Upgrading from the old 1070 + VM setup

Earlier versions of this repo ran four GTX 1070s in a microVM. To move an installed box to the 5070 + 5060 Ti layout:

1. **Pull and stage the new config** (it takes effect at the next boot, so nothing changes under the running system):
   ```sh
   cd ~/llama-box
   git add -A && git commit -m "llama: local settings"   # skip if nothing changed
   git pull --rebase
   nixos-rebuild boot --flake .#llama --sudo --max-jobs 1
   ```
   If you had edited the old `pascal` block in `settings.nix`, the pull stops on a conflict there. Delete the whole `pascal = { … };` block and the conflict markers, keep your `disk` and `user` values, then `git add settings.nix && git rebase --continue`.
2. **Swap the hardware.** Power off, remove the 1070s and their risers, and fit the 5060 Ti. Keep the 5070 in the x16 slot with the monitor on it.
3. **Boot and check** (section 4). The BIOS virtualisation and IOMMU settings can stay as they are; nothing uses them now.
4. **Tidy up.** The VM's leftover state can go: `sudo rm -rf /var/lib/microvms`. Push your settings commit if this box has push access.

Updating llama.cpp to the latest master:

```sh
nix flake update llama-cpp && nixos-rebuild switch --flake .#llama --sudo
```

## 4. Check it's working

```sh
nvidia-smi                               # both cards, with llama-server using each
systemctl status llama-model-fetch       # GGUF download (first use of a model, tens of GB)
journalctl -fu llama-server              # the devices in use and how --fit placed the layers
curl -H "Authorization: Bearer $(sudo sed -n 2p /var/lib/llama-secrets/api-keys)" localhost:8080/v1/models
```

Web UI: `http://llama:8080`.

These checks are for llama-server. Basalt is the default engine and starts at boot instead ([Basalt](#basalt-the-default-engine)); run `sudo systemctl start llama-server` first to try them.

## Remote access (Tailscale)

The chat UI and the OpenAI-compatible API can be reached from anywhere over HTTPS at `https://llama.<your-tailnet>.ts.net`, via Tailscale, with no router ports opened. Settings in `settings.nix` → `remote`:

| `expose` | Who can reach it |
|---|---|
| `"funnel"` (default) | **anyone on the internet**. The API key is what protects it. |
| `"tailnet"` | only devices signed in to your Tailscale account |
| `null` | nothing exposed. Tailscale still runs for SSH and the like. |

**This publishes llama-server only.** Basalt, the default engine, is not on this address, so the address answers 502 while Basalt runs. Reach Basalt at `http://llama:8081` from the LAN or from any device signed in to your Tailscale account.

**Authentication** is llama-server's built-in API key:
- Every API route needs it. Only `/health` and the web UI's static files are public.
- On first boot a random key is generated into `/var/lib/llama-secrets/api-keys`, on the machine and never in this repo. The same key is required on the LAN port too.
- Read it with `sudo cat /var/lib/llama-secrets/api-keys`.
- Add more keys one per line (e.g. one per device), then `sudo systemctl restart llama-server`.

### One-time setup

```sh
sudo tailscale up                               # open the printed URL and log in
sudo systemctl restart llama-tailscale-expose   # applies serve/funnel
journalctl -u llama-tailscale-expose -b         # shows the URL, or what's missing
```

For Funnel, the Tailscale admin console has to allow it, and HTTPS certificates must be on for the tailnet. If either is missing, the unit's log prints the link to enable it. Enable it, then restart the unit again.

### Using it

- **Chat UI:** open `https://llama.<tailnet>.ts.net`. Paste the key into the UI's settings (API key field).
- **API** (OpenAI-compatible):
  ```sh
  curl https://llama.<tailnet>.ts.net/v1/chat/completions \
    -H "Authorization: Bearer $LLAMA_KEY" -H "Content-Type: application/json" \
    -d '{"messages":[{"role":"user","content":"hello"}]}'
  ```
  Coding agents and other OpenAI-compatible clients: base URL `https://llama.<tailnet>.ts.net/v1`, API key = the key.

**Security notes.** With Funnel, the URL is public and discoverable through certificate-transparency logs. The 256-bit random key makes guessing impractical, but llama-server has no rate limiting or per-user accounts. If you only need it on your own devices, `"tailnet"` is the safer choice. To revoke a key, delete its line and restart `llama-server`.

## Monitoring dashboard

Grafana shows each card's temperature, power, VRAM, utilisation, fan, clocks, power limit and P-state. It also shows tokens/s and requests for whichever engine is running (Basalt or llama-server), host CPU, CPU temperature, RAM and disk, and whether an engine is up.

| Where | URL |
|---|---|
| LAN | `http://llama:3000` |
| Remote (`settings.remote.dashboard`) | `https://llama.<tailnet>.ts.net:8443`. `"funnel"` = public, `"tailnet"` = your devices only, `null` = off. |

**Login:** user `admin`. The password is generated on the machine at first start:
```sh
sudo cat /var/lib/grafana-secrets/admin-password
```
You can change it in Grafana afterwards. It's only used to create the account on first start.

**How it's wired**
- `prometheus-nvidia-gpu-exporter` reports both cards.
- The node exporter covers CPU, RAM, disk, CPU temperature and systemd unit states.
- llama-server runs with `--metrics`. Prometheus scrapes it with its own key, `/var/lib/llama-secrets/metrics-key`, which is also added to the server's key list. Basalt takes only one key, the first in the file; `llama-api-key-init` copies it to `first-key` beside it for Prometheus. After changing the first key, run `sudo systemctl restart llama-api-key-init`.
- Prometheus keeps 30 days of 5-second samples, on `127.0.0.1:9090` only.
- The dashboard is generated from `modules/monitoring/dashboard.nix` and provisioned read-only. Change it in the repo, or use *Save as* in Grafana for your own copy.

The Prometheus scrape and Grafana ports are LAN/localhost only. Only Grafana's login page is reachable remotely.

## Tutor (a learning buddy for a child)

Open WebUI in front of the local LLM, set up for a five-year-old: one locked model, the **Learning Buddy**, that answers with examples, ends every answer with three things to find out next, and keeps to child-appropriate topics. She can talk to it and it talks back. Speech never leaves the box:

| | What | Where it runs |
|---|---|---|
| Chat | Open WebUI, `127.0.0.1:8090` | CPU, ~1 GB RAM |
| Her voice → text | Whisper `small.en` (faster-whisper, inside Open WebUI) | CPU |
| Answers → voice | Kokoro 82M, `127.0.0.1:8880` | CPU |
| Thinking | the default engine: Basalt's first model (`qwen4-35b-basalt`) | the GPUs, as usual |

**URL:** `https://llama.<tailnet>.ts.net:4443`, on your own Tailscale devices only. Browsers only allow the microphone over HTTPS, so there's no plain LAN address. Port 4443 is one Funnel can't publish, so it can't be made public by mistake.

Settings are in `settings.nix` → `tutor` (port, voice, speed, temperature, thinking on/off, Whisper model, starter questions). The prompt is `modules/tutor/system-prompt.txt`. **Her name is not in this repo.** The prompt uses `{{USER_NAME}}`, which Open WebUI fills in from the name on her account.

### First-time setup

1. Rebuild. The first build compiles Open WebUI from source, because its licence keeps it out of the NixOS binary cache, so it takes a while.
2. Kokoro downloads its model (~330 MB) on first start. Wait for `listening`:
   ```fish
   journalctl -fu kokoro-tts
   ```
3. Publish it on the tailnet and check that `:4443` is listed:
   ```fish
   sudo systemctl restart llama-tailscale-expose
   tailscale serve status
   ```
4. On your own device, open `https://llama.<tailnet>.ts.net:4443` and **sign up**. The first account becomes the admin, and sign-up closes after it.
5. Create her account: profile picture (bottom left) → **Admin Panel** → **Users** → **Add User**. Put her first name as the name, since the tutor calls her by it. Any made-up email works as her login (e.g. `name@home.lan`). Set the role to **user**.
6. Apply the tutor to both accounts:
   ```fish
   sudo systemctl restart open-webui
   journalctl -u open-webui -b | grep tutor-sync   # "updated model 'tutor'", "read-aloud on ... for <her name>"
   ```
7. On her computer: sign in to Tailscale with your account, open the URL, sign in as her and allow the microphone.

Run step 6 again whenever you add another child's account.

### Using it

- **Microphone button:** she says a question, it's typed for her, and she presses send.
- **Waveform button (voice mode):** a hands-free conversation. She talks and it answers out loud, back and forth.
- Answers are read aloud automatically on her account. The speaker button under an answer replays it.

### What's locked

- Her account sees only the Learning Buddy. The model underneath is hidden from the picker and carries the same prompt, so even a `?models=` link gets the tutor.
- She can't see or change the prompt or parameters. She can't upload files, search the web, make images, run code, use temporary (unsaved) chats, or delete chats.
- You can read her chats: **Admin Panel** → **Users** → the **Chats** button on her row.
- Open WebUI's settings come from `modules/tutor/default.nix` on every start (`ENABLE_PERSISTENT_CONFIG=False`). Changes made in its admin panel last until the next restart, so make lasting ones in the repo.

The tutor preset is written into Open WebUI's database before each start by `modules/tutor/sync-preset.py`. It needs an admin account to own it, which is why step 6 comes after signing up. The preset's model follows the default engine: the first entry of `settings.basalt.models` while `basalt.autostart` is true, else `llm.model`.

**Limits.** A small local model will sometimes get facts wrong, so sit with her for the first sessions. Whisper and Kokoro share the CPU with any MoE experts the engine keeps in RAM, so a long spoken answer can slow generation a little. Whisper downloads its model the first time she uses the microphone. `base.en` is faster than `small.en` if that first reply feels slow.

## Story time (picture books in the tutor)

**Story Time** sits next to the Learning Buddy in her sidebar. It reads picture books to her, helps her practise reading them herself, and can open your PDFs and videos on her laptop. She says "read me Peter Rabbit" and it shows the first page with its picture and reads it aloud. "Next" (or "yes", "more") turns the page, "back" and "again" do what they say, and any other question ("why did Peter lose his shoes?") gets a short answer from the tutor about the pages read so far, without spoilers. After the last page it asks her three questions about the story.

Books are **prepared ahead** by you, never on the fly: the text is downloaded, split into short pages, and a picture is painted for every page. You look through the whole book and approve it, and only then does she see it. Reading uses no extra GPU memory and works without the internet.

### Choosing books

Only books in `settings.nix` → `stories.books` can be prepared. Each is a [Project Gutenberg](https://www.gutenberg.org) ebook number, with optional `start`/`end` lines to take one story out of a collection. The starting list is seven of the gentler Beatrix Potter tales, with a note on each. Read a book before adding it: old children's books can be frightening or dated in ways a picture-book cover doesn't show.

**Your own PDFs** work too: give a book `pdf = "/path/to/book.pdf";` instead of a Gutenberg number. For a picture book (the default, `pictures = "pdf"`), each PDF page becomes a story page and the page itself is the picture, so nothing is painted. Its words are read aloud, and scanned pages are read with OCR (tesseract). Use `pages = "2-30"` to skip covers and notes. A text-only ebook takes `pictures = "paint"` and is split and painted like a Gutenberg book. PDFs are for her own use on this box: Story Time only serves them on your tailnet.

### Preparing a book

```fish
storybook list                     # the allow-list and how far each book is
storybook make peter-rabbit        # add + plan + paint (asks for your sudo password)
storybook review peter-rabbit      # look through it (link below)
storybook approve peter-rabbit     # now it's in Story Time
```

What each step does, if you'd rather go one at a time:

| Step | What happens |
|---|---|
| `storybook add NAME` | Downloads the text, removes Gutenberg's header, footer and notes, and splits it into pages of about `wordsPerPage` words at sentence ends. |
| `storybook edit NAME` | Opens the pages in `$EDITOR`. Cut a scary sentence, fix a title page that slipped in, merge or split pages. Later steps only redo the pages you changed. In a PDF picture book each block is one PDF page, so fix words but keep the number of blocks. A block with just `-` is shown without being read. |
| `storybook plan NAME` | The LLM (the default engine, so it must be running) reads the book and fixes each character's look, so they're drawn the same on every page. For each page it describes one calm picture, choosing a safe moment if the page is frightening, and **marks pages for you to check** if the text is frightening, violent, about death, very sad, or has dated or unkind words. |
| `storybook paint NAME` | Paints the pages that need a picture (see below). For a PDF picture book it renders the PDF's pages instead. |
| `storybook review NAME` | Writes a review page with every page, its picture and the planner's notes. Marked pages are highlighted. Open it on this box (`firefox /var/lib/storybook/books/NAME/review.html`), or from your own devices at the `https://llama.<tailnet>.ts.net:4445/review.html` link it prints, which lasts until you press Ctrl-C. |
| `storybook redo NAME PAGE` | Paints one page again with a new seed. Add `--scene "..."` to describe the picture yourself. |
| `storybook approve NAME` | Copies the book into Story Time. `storybook unpublish NAME` takes it out again. |

New books show up as starter buttons in Story Time after `sudo systemctl restart open-webui`. Before that she can still ask for them by name.

### Painting: local or cloud

`stories.images.backend` picks where pictures are painted.

- **`"local"`** (default): [FLUX.2 \[klein\] 4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) (Apache 2.0, 4 steps) run by [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp) on the 5070. Both cards are full with the LLM, so **`storybook paint` stops llama-server while it paints and starts it again afterwards**: the tutor is unavailable for those few minutes, so paint when she isn't using it. The first run downloads about 9 GB into `<llm.modelDir>/storybook/` (the 4B model in Q8_0, its Qwen3 4B text encoder and the FLUX.2 VAE). Expected speed, an estimate not yet measured on this box: about 5 to 10 seconds a picture at 1024×768, plus about a minute to load the painter and then llama-server again. So a 15-page Potter tale takes roughly 3 to 5 minutes. `paint` prints the real time per page.
- **`"cloud"`**: any OpenAI-style `/v1/images/generations` API, set in `stories.images.cloud` (endpoint, model name). Put the key on the box, never in this repo: `sudo install -m 600 /dev/stdin /var/lib/storybook/image-api-key`, paste it, then Ctrl-D. Only the picture descriptions leave the box. llama-server keeps running. Check the provider's current model names and sizes. OpenAI's landscape size is `1536x1024`, set it in `stories.images.size`.

Every picture starts with `stories.images.style` (soft watercolour picture-book style, no text), so change the look there. The pictures are as safe as the descriptions and the model make them, and your review is the real check: nothing reaches her until you approve it.

### Reading practice (paced reader)

"Let's practise reading", "let me read" or "read with me" switches Story Time to practice on the book she's reading, from the page she's on. With one book ready it starts on that one, otherwise it asks which.

1. It shows one short line in big letters (a whole sentence, or a part of up to 8 words), with the page's picture, and reads it slowly, one word at a time.
2. She reads the line back into the microphone.
3. If she got (nearly) all of it, she gets praise and the next line. If not, it helps with up to two words she missed: big words are sounded out in chunks ("gar... den... garden!"), short ones are said for her to repeat. Then she has another go. After a second try they read it together and move on.

"Again" repeats the line, "skip" or "too hard" moves on, and "stop practising" goes back to normal reading on the same page. Practice works with the chat books, not yet with PDFs open in Zathura.

**Limits.** Her reading is checked from Whisper's transcript, and Whisper sometimes hears the right word when she said something close. So the check is generous, and it doesn't replace sitting with her. Voice mode (the waveform button) makes it hands-free: she reads, and it answers.

### On her laptop: PDFs in Zathura, videos in mpv

Story Time can also open things on her laptop (kidbook). It uses a small helper there, `modules/kid-remote`, which can only open files in two folders you fill: `/srv/kid-library/books/*.pdf` and `/srv/kid-library/videos/*`. The file name is the title, so `the-gruffalo.pdf` becomes "The Gruffalo". There's no review step for these, because you chose the files.

- "Read the Gruffalo": the PDF opens in Zathura, full screen, one page at a time, and Story Time reads that page's words aloud. Scanned pages are read with OCR. "Next", "back", "again", "start again" and "stop" work the same as in the chat, and so do questions about the story.
- "Watch dino dance": the video plays full screen in mpv. "Pause", "keep playing" and "stop" control it.
- "Which stories do you have?" lists the chat books, the PDFs and the videos.

The helper listens on port 7655 over Tailscale only, since the laptop's firewall trusts only `tailscale0`, and every request needs its token. It has no way to run anything else. Setup:

1. On the laptop, enable it (in the kidbook host config) and rebuild:
   ```nix
   imports = [ ../../modules/kid-remote ];
   services.kid-remote = { enable = true; user = "kid"; parent = "eric"; };
   ```
2. Copy the token it made over to llama, then restart the tutor:
   ```fish
   ssh kidbook sudo cat /var/lib/kid-remote/token | sudo install -m 600 /dev/stdin /var/lib/storybook/laptop-token
   sudo systemctl restart open-webui
   ```
3. Put files in place from llama:
   ```fish
   scp ~/books/the-gruffalo.pdf kidbook:/srv/kid-library/books/
   ```

`stories.laptop.url` in `settings.nix` is the laptop's address (MagicDNS name `kidbook`). Set `laptop = null` to turn this off. If the laptop is off or asleep, Story Time carries on with the chat books.

### How it fits together

| Part | Where |
|---|---|
| `storybook` command | `modules/stories/storybook.py`. Runs as root (it reads the LLM's key and stops/starts whichever engine is running). Books are kept in `/var/lib/storybook/books/` |
| Approved books | `/var/lib/storybook/public/NAME/` (`book.json` + `pNN.webp`), served by Tailscale at `https://llama.<tailnet>.ts.net:4443/stories/`, the tutor's own address, tailnet only |
| Story Time reader | `modules/stories/story-time.py`, an Open WebUI pipe that `sync-stories.py` installs before every start, with the tutor's prompt plus story rules. It also pins the tutor and Story Time in her sidebar. Edit it in the repo, not in the admin panel. |

## Maths Time (a maths game in the tutor)

**Maths Time** sits in her sidebar next to the Learning Buddy and Story Time. She taps a starter button or just says what she'd like ("let's count", "take away", "surprise me"), and it shows a picture and asks out loud: *"3 ducks are in the pond. 2 more swim over. How many ducks are there now?"* She answers by voice or by typing.

| Activity | Level 1 | Level 2 | Level 3 |
|---|---|---|---|
| Counting (how many frogs?) | 1 to 5 | 3 to 10 | 6 to 20, in rows of ten |
| Adding (some more come along) | to 5 | to 10 | to 20 |
| Take away (some go away) | from 5 | from 10 | from 20 |
| What comes next | after, to 10 | before and after, to 10 | to 20 |
| Which has more | pictures to 5 | pictures to 10 | numbers to 20 |
| Shapes | corners and sides of a triangle, square, star | adds the circle | several shapes at once |
| Patterns | red, blue, red, blue | AAB and ABB | ABC and AABB |

- **Right:** praise, then the reason with the counting she can copy ("Start at 3 and count on 2 more: four, five. 3 and 2 make 5."), then the next one.
- **Wrong:** "Good try! Not quite", a clue (for take away, the ones that went are crossed out), and the same question again. Wrong a second time, they work it out together and move on. Saying "help" or "I don't know" gives the clue too.
- **Level:** every activity starts at `settings.nix` → `maths.startLevel`. Four right first time in a row moves up a level, two worked-out answers in a row move down, and she can say "harder" or "easier".
- **Exploring:** every few questions there's something to try at home ("Line up 5 grapes, eat 1, and count how many are left"). After five questions she's offered three related things to do next. Saying "stop" or "bye" ends with her score and three things to try with a grown-up.

**Why the sums are done by code.** Language models are unreliable at arithmetic and at counting things in a picture, and a tutor that's confidently wrong about 3 + 2 does harm. So the questions, answers, checking, clues and explanations all come from `modules/maths/maths-time.py`, plain Python, and the pictures are drawn from the same numbers the answer is worked out from. The LLM is only asked when she says something that isn't an answer ("why is zero nothing?"). It gets the tutor's prompt plus "don't do sums or counting", and if its reply still states a sum or number fact that's wrong ("two and two make five", "a triangle has four sides"), the reply is replaced with "Let's ask Dad about it later". That check catches facts said the way you'd say them to a child, not every possible wording, so the model is told not to do sums at all as well.

**Pictures** are emoji, which Open WebUI leaves out when it reads an answer aloud: the screen shows the ducks, the voice only asks the question. The laptop has Noto Color Emoji for them.

**Setup:** nothing beyond the tutor's. After the rebuild, `sudo systemctl restart open-webui` installs it and pins it in her sidebar (`journalctl -u open-webui -b | grep maths-sync`).

**Testing the game without the box:**
```fish
python3 -I modules/maths/test_maths_time.py
```
It generates thousands of questions at every level and checks each answer against what its picture shows, checks how answers are heard ("fife", "for", "it's seven"), and plays through whole games with a stand-in for the LLM.

**Limits.** Whisper has to hear her answer as a number, and a small child's "four" can come out as "for" or "fore". Those are accepted when they're the whole answer. If it mishears, she can tap the answer in instead. Her level and score live in the chat itself, so a new chat starts at `startLevel` again. You can read her answers like any other chat (Admin Panel → Users → Chats).
## Diary (her own diary in the tutor)

**My Diary** sits next to the Learning Buddy and Story Time in her sidebar. She tells it about her day by talking, the same way she talks to the tutor. It writes down what she says under today's date, says it back to her warmly (sometimes naming the feeling, "that sounds exciting!", so she learns the word), and asks one question to help her remember more: who was there, what it looked or sounded like, what the best bit was.

When she says **"read my diary"**, **"what did I do yesterday?"** or **"read Monday"**, it reads that day back as a short diary page in her own voice: *"Today I went to the park with Mum and Dad. We saw a big fluffy dog."* The local LLM writes the page from her words only, without adding anything she didn't say, and keeps it until she adds more that day. She can also ask "when did I go to the beach?" (answered from the last `daysBack` days) or "which days are in my diary?". Saying "hello" tells her today's date.

Settings are in `settings.nix` → `journal` (name, how far back she can ask, starter buttons). It uses the tutor's prompt for its content rules, so the same limits apply, and its voice and model.

### What you can see

Everything in her diary is readable by you, and the diary tells her so honestly if she asks whether it's secret ("Dad can read it too"). On the box:

```fish
diary                    # every day in her diary; ! marks a day with a word like hurt, scared, sad or secret
diary show               # today: the diary page and everything she said, with times
diary show yesterday     # or a weekday, or 2026-12-16
diary forget 2026-12-16  # remove a day (asks first)
```

The `!` mark is a simple word list, not a judgement: it only says "have a look at this one". If she says something that sounds sad, scary or unsafe, the diary is gentle with her and tells her to go and find you or another grown-up she trusts. It doesn't ask her for details.

Her diary chats are also kept in Open WebUI like her tutor chats (**Admin Panel** → **Users** → **Chats**), and she can't delete them.

### Where it's kept

`/var/lib/open-webui/data/journal/<her account id>/<date>.json`, one small file per day, on this box only. Nothing goes to the internet. Dates follow the box's time zone (`settings.timeZone`). It's in Open WebUI's state directory, so it goes wherever you back that up.

The diary is an Open WebUI pipe (`modules/journal/diary.py`), installed before every start by `modules/journal/sync-journal.py`, like Story Time. After the first switch, `sudo systemctl restart open-webui` pins it in her sidebar (it's done for every non-admin account).

## Clock & Calendar (lessons for the tutor's user)

A web app next to the tutor, at `https://llama.<tailnet>.ts.net:4443/clock/` (same address, tailnet-only). It talks in the tutor's Kokoro voice, and she answers by tapping, so it suits a child who can't read yet.

- **Clock:** a live analog clock (short red hour hand, long blue minute hand). Tap it to hear the time ("It's twenty past four in the afternoon").
- **Calendar:** today's page (day, date, month, season) and this month's grid. Tap any day to hear its date and how many sleeps away it is. Special days show a countdown.
- **Clock games:** Meet the clock, O'clock, Half past, Quarter past and quarter to, Counting by fives.
- **Calendar games:** Days of the week, Reading the calendar, Months and seasons, Counting sleeps.

Each game has **Learn** (spoken slides with moving hands and highlighted days) and **Play** (five questions, a star for each right answer). She either picks the answer or sets the clock's hands herself. A first miss gets a hint aimed at that mistake (for example "For half past, the long blue hand points down to 6"). A second miss shows and explains the answer.

**The model is not used here.** `web/app.js` picks each time and date, draws it, words it and checks her answer, so it can't misread a clock face or miscount days. `clock-server.py` serves the page and turns those fixed sentences into speech with Kokoro, caching each sentence in `/var/lib/clock-calendar/speech`. If Kokoro is down the text still shows, and the browser's own voice is tried instead.

Settings are in `settings.nix` → `clockCalendar` (hemisphere for seasons, first day of the week, special days). Stars are kept in her browser. Each game question's result (game, question, right or not) is also appended to `/var/lib/clock-calendar/progress.jsonl` for the [weekly note](#weekly-note-for-you).

**Birthdays** stay out of this public repo. Put them on llama:
```fish
sudo mkdir -p /var/lib/clock-calendar
echo '[{"month": 3, "day": 14, "name": "Your birthday", "emoji": "🎂"}]' | sudo tee /var/lib/clock-calendar/events.json
```
The file is read on every page load, so no restart is needed.

**Check it:**
```fish
systemctl status clock-calendar
tailscale serve status        # :4443 lists /clock
curl -s 'http://127.0.0.1:8095/speak?text=half%20past%20three' -o /tmp/t.mp3; and mpv /tmp/t.mp3
```

## Weekly note (for you)

Every Sunday at 6 pm the box writes a note about her week: how much she used it and when, **what she asked about** (her questions in her own words, grouped into topics), **what she read** (books read to her, reading-practice lines and the words she needed help with), **maths** (questions per activity, right first time, with a clue, shown the answer, her level, and the ones she found tricky), her **diary** days, **Clock & Calendar** games, and **worth a chat**: things she said that a word list picked out (hurt, scared, sad, secret, hit me…), each with when, where and what came just before, split into things about herself and big questions (why do things die?), plus things she said she loves. It's made again at 3 am on Monday so Sunday evening is included.

**Where to read it:** in the tutor you already use. Your admin account has a **Weekly Note** model pinned in the sidebar (a child's account can't see it). Open it and say:

- **show** (or just open it and tap *This week*): the newest note
- **last week**, **2 weeks ago**, or a date like **2026-12-09**: an older one; **list**: every week
- **make it now**: rebuilds this week's note so far (takes a minute or two)
- any question, like *"what did she ask about animals?"* or *"which sums did she find hard?"*: answered by the local model from that week's facts only, with any number it gives that isn't in the facts flagged

Or on the box:
```fish
learning-note                   # the newest note (it runs itself with sudo)
learning-note list
learning-note show 2026-12-09   # the week with that day in it
learning-note make --print      # this week so far, now
learning-note make --last-week --no-llm   # counts only, without the model
systemctl list-timers 'learning-note*'
```

**What's counted by code and what the model writes.** Every number, date, list and quote in the note comes from `modules/learning-note/learning-note.py` reading what the activities recorded: her chats in Open WebUI's database (read-only), the markers Story Time and Maths Time put in their replies (the page, the practice line, the game state), the diary's files, and Clock & Calendar's log. The local model only writes a 2-4 sentence opening, picks topic names for her questions, and suggests up to three chat ideas. Those parts are marked in the note, and they're checked first: an opening with a number that isn't in the counts is dropped, and topics or ideas that point at questions she didn't ask are dropped. If the LLM engine (Basalt or llama-server, whichever is the default) is down, the note is made without them.

**The worry list** is a wide word net, so expect false alarms (a story, a game, "I hate peas", a misheard word). It's there so nothing slips past you, not as a verdict. Her read-backs during reading practice aren't counted as her words (they're the book's).

**Privacy.** Notes stay on this box: `/var/lib/learning-note/<her account id>/<Sunday>.md` (root only), with the facts behind each in a `.json` next to it, plus a copy in Open WebUI's state directory for the Weekly Note model. Her name and words are never in this repo. The note is for admin accounts only.

Settings are in `settings.nix` → `learningNote` (model name, when it's made, bedtime for the "used after bedtime" line, weekday and weekend, kept the same as her laptop's screens-off time). The minutes in the note are time in the tutor and its activities, counted from when she talked or played. That's a different number from the laptop's whole-screen time.

If the backups module is installed, the note ends with a short **Backups** section from its own health summary (`/var/lib/kid-backup/status/summary.json`): when each machine was last backed up, and anything that needs a look. To keep old notes in the backup too, add `/var/lib/learning-note` to the backup's paths.

### Adding an activity

A new activity in the tutor (an Open WebUI pipe) is counted and its replies' times added automatically, under its model name, and what she says in it goes through the worry list. To get proper counts into the note, either:

- **Write a feed** (simplest, any language, any service): append one JSON line per thing she did to a file, and add it in the module:
  ```nix
  services.learning-note.feeds.music = {
    title = "Music";
    path = "/var/lib/kid-music/progress.jsonl";   # or url = "http://kidbook:7655/progress"; tokenFile = ...;
  };
  ```
  A line: `{"time": "2026-12-16T17:05:00+11:00", "item": "Copy the tune", "ok": true, "first_try": false, "question": "C E G", "said": "optional: her own words"}`. Only `time` and `item` are needed. The note shows each activity's items with how many times, how many right and right first time, and the ones she didn't get. With more than one child, add `"child": "<account name>"`. Something on her laptop can serve the lines over the tailnet with `url` (and a bearer token in `tokenFile`).
- **Or write a reader** in `learning-note.py`: a function that gets one chat's messages and adds to the week, registered in `READERS` by model id (see `read_maths` for one that rebuilds every question from the game state).

The checks: `python3 -I modules/learning-note/test_learning_note.py` plays a made-up week through the real Story Time and Maths Time pipes and checks every count.

## Desktop (local display on the 5070)

XMonad, Xmobar, Rofi, Ghostty and the apps live in their own repo, [desktop-config](https://github.com/SamAltmaniac/desktop-config), used here as a flake input. Its README has the keys, what each part of the bar means, and how to try a change before pushing it. `modules/desktop/` passes it this repo's settings: `user`, `llm.port`, `sataDrives`, `weather`, and the laptop's `desktop` block.

To pull in changes made there:

```fish
nix flake update desktop-config
sudo nixos-rebuild switch --flake .#llama   # or .#laptop
```

The desktop on kidbook (`modules/kid-desktop/`) is separate and stays in this repo.

## Switching models

`settings.llm.model` picks a profile from `settings.llm.models`:

| Profile | Model | Type | File | Notes |
|---|---|---|---|---|
| `qwen4-35b` (default) | Qwen4-35B-A3B, UD-Q5_K_XL | MoE, 3B active | 43.2 GB (2 parts) | n-gram table in RAM; `--fit` keeps some experts in RAM too |
| `inkling-2-mini` | Inkling 2 Mini, Q8_0 (ggml-org) | looped MoE, 3.4B active | 27.8 GB | strong for its size; a few GB of experts in RAM |
| `gemma-4-26b` | Gemma 4 26B-A4B, Q8_0 | MoE, 3.8B active | 26.9 GB | a few GB of experts in RAM |
| `muse-glimmer-30b` | Muse Glimmer 30B, UD-Q5_K_XL | **dense** 29.6B | 21.8 GB | agent-tuned; slowest; all on the GPUs |
| `muse-glimmer-1.5` | Muse Glimmer 1.5 30B, Meta's INT4 Q4_K (+ DFlash drafter, + vision) | **dense** 30B | 15.7 + 1.9 + 1.7 GB | Dec 2026 coding/agent update; QAT 4-bit; speculative decoding; reads images; all on the GPUs |

The "in RAM" sizes depend on how much VRAM the desktop is using when llama-server starts. Experts in RAM cost some speed but little else. A dense model has no experts to move, so its layers would go to the CPU whole, which is much slower. That's why Muse Glimmer uses a quant that fits on the GPUs.

To switch, edit the `model` line, then:
```sh
nixos-rebuild switch --flake .#llama --sudo
journalctl -fu llama-model-fetch    # first use only: downloads into /models/<profile>/
```
llama-server starts by itself when the download finishes. Models already downloaded stay on disk, so switching back is instant. Delete `/models/<profile>` to free space.

To add a model, copy a profile:
- `repo`: the Hugging Face repo.
- `include`: download patterns. For split GGUFs in a subfolder, use `"FOLDER/*"`.
- `file`: the GGUF to load. For split files, use the `-00001-of-0000N` part.
- `context`: context size for this model.
- `args`: extra llama-server flags for this model only.
- `draft` (optional): a speculative-decoding draft GGUF from the same download, passed as `--model-draft`. Put its `--spec-type` in `args`.
- `mmproj` (optional): a vision projector GGUF from the same download, passed as `--mmproj`, so the model can read images.

## Basalt (the default engine)

[Basalt](https://github.com/jesdga95/basalt) is a Blackwell-only engine with its own model packs. `modules/basalt` packages its v0.12.0 Linux release and runs it as `basalt.service` on port 8081, set up in `settings.basalt`. It never runs alongside llama-server, because both need the GPUs: starting one stops the other.

### Which engine is the default

`settings.basalt.autostart = true` makes Basalt the default. One switch moves everything (`modules/engine.nix`):

| | Basalt default (now) | llama-server default (`autostart = false`) |
|---|---|---|
| Starts at boot | `basalt` | `llama-server` |
| Tutor, diary, Story Time, Maths Time, `storybook plan` | `:8081`, first model in `basalt.models` | `:8080`, `llm.model` |
| OpenCode's default model | first model in `basalt.models` | `llm.model` |
| Llm dot in llama's bar | Basalt | llama-server |
| Public address (`remote.expose`) | not served (502) | llama-server |

- `sudo systemctl start llama-server` still swaps to llama-server for a while, but the tutor and the other apps don't follow: they are off until `sudo systemctl start basalt`, a reboot or the next rebuild.
- Basalt needs the first model's pack on disk. Before the first rebuild with this setting, check with `ls -lh /opt/models/basalt/Qwen4-35B-A3B-NVFP4.basalt`.
- If someone loads another model in Basalt, the tutor's next question swaps back to its own model first (1 to 2 minutes).
- Basalt accepts only the **first** key in `/var/lib/llama-secrets/api-keys`. Clients using another line get 401.

### Models and switching

`settings.basalt.models` lists the packs. `basalt-fetch` downloads any that are missing into `<llm.modelDir>/basalt/`, one after another (235 GB for all seven). One Basalt server holds all of them behind its router, with one model loaded at a time:

| Alias | Model | Pack | Cards |
|---|---|---|---|
| `qwen4-35b-basalt` | Qwen4-35B-A3B, NVFP4 | 34.4 GB | 5070 + 5060 Ti peer; n-gram table read from the array |
| `flash-next-basalt` | Qwen3.8-Flash-Next 177B, UD-IQ1_S | 70.4 GB | 5070 + 5060 Ti peer; experts that don't fit come from RAM and the array |
| `inkling-2-mini-basalt` | Inkling 2 Mini, NVFP4-MX8 | 19.6 GB | 5070 + 5060 Ti peer |
| `mistral-5-nano-basalt` | Mistral 5 Nano Preview 95B, MXFP4 | 59.2 GB | 5070 + 5060 Ti peer; the rest in RAM, the coldest experts from the array ([details](#mistral-5-nano-will-it-fit)) |
| `muse-glimmer-1.5-basalt` | Muse Glimmer 1.5 30B (dense), NVFP4 + DFlash 2 drafter | 19.3 GB | layers split over 5070 + 5060 Ti; reads images and video |
| `gemma-4-26b-basalt` | Gemma 4 26B-A4B | 18.4 GB | 5060 Ti alone, some experts in RAM |
| `gemma-4-12b-basalt` | Gemma 4 12B | 14.4 GB | 5060 Ti alone |

Ways to switch models (each swap takes about 1 to 2 minutes, reading the pack off the array):
- **Per request:** set `"model": "<alias>"`. Basalt finishes the running request, swaps, then answers, and clients just wait.
- **By hand:** the stats page at `http://llama:8081/` has a model menu in the top bar with load and unload buttons, and a test chat.
- **Ahead of time:** `curl -X POST localhost:8081/v1/load -H "Authorization: Bearer $key" -d '{"model":"flash-next-basalt"}'`.

The server lists only the packs already on disk, so it can start while the others are still downloading. Run `sudo systemctl restart basalt` to pick up new ones.

```fish
nixos-rebuild switch --flake .#llama --sudo
journalctl -fu basalt-fetch                     # one line per pack: have / fetching / done
sudo ls -l /models/basalt/.cache/huggingface/download/   # size of the pack being fetched
basalt doctor                                   # driver, cards, cuBLAS, Python: one line per problem

sudo systemctl start basalt                     # already on after a boot; stops llama-server
journalctl -fu basalt                           # load progress; ready when it says "ready"
curl -s localhost:8081/v1/models -H "Authorization: Bearer $key"
curl -s localhost:8081/v1/chat/completions -H "Authorization: Bearer $key" \
    -H 'Content-Type: application/json' \
    -d '{"model":"qwen4-35b-basalt","messages":[{"role":"user","content":"Explain RAID 0 in two sentences."}],"max_tokens":400}'
# llama.cpp for now: sudo systemctl start llama-server
```

`$key` is the first key line of `/var/lib/llama-secrets/api-keys`. Basalt uses the same key file as llama-server.

Change settings in `settings.nix`, not with the console's config editor (the cogwheel): the config is written afresh every time Basalt starts, so edits made there are lost.

To add a pack, copy an entry in `settings.basalt.models` and rebuild. To drop one, comment it out and delete its `.basalt` file.

### Chatting with Basalt by voice (Open WebUI)

The tutor's Open WebUI (`https://llama.<tailnet>.ts.net:4443/`) also lists Basalt's models. Sign in with the **admin** account and pick one in the model menu. For Qwen4 pick **qwen4-35b-basalt (plain chat)**: the tutor runs on that same model, so the bare entry is hidden and carries her prompt. It has the tutor's speech built in: the microphone button (Whisper), the speaker under each answer, and call mode for hands-free talking. Choose your own voice under Settings → Audio.

- Only admin accounts see Basalt's models: Open WebUI shows models that nobody was given access to only to admins, so a child's account still gets only the Learning Buddy. Don't add Basalt models in Admin → Models unless you mean to share them.
- The tutor and your own chats share one engine, one model at a time. If you are chatting with another model, her next question waits for a swap back to Qwen4.
- Picking a Basalt model that isn't loaded makes Basalt swap to it (1 to 2 minutes for the first answer).

### What fits where (dry run)

`--gpu-plan` reads a pack's headers and prints, as JSON, what the start would place on each card and in RAM. It loads nothing:

```fish
env CUDA_DEVICE_ORDER=PCI_BUS_ID basalt --model /models/basalt/Qwen4-35B-A3B-NVFP4.basalt \
    --serve --kv int8 --max-context 65536 --gpu 1,0 --gpu-mode peer --gpu-plan
```

### Mistral 5 Nano: will it fit?

Its experts take about 46 GiB. The two cards and 32 GB of RAM can't hold all of them, so Basalt keeps the most used ones there and reads the rest from the array while it answers. That works, but every such read slows the answer. See how much is left over before drawing conclusions from the speed:

```fish
sudo systemctl stop basalt llama-server
set pack /models/basalt/Mistral-5-Nano-Preview-MXFP4.basalt

# 1. Dry run: what goes on each card and in RAM (loads nothing)
env CUDA_DEVICE_ORDER=PCI_BUS_ID basalt --model $pack --serve --kv int8 --max-context 65536 \
    --gpu 1,0 --gpu-mode peer --ram-reserve-mib 2048 --gpu-plan

# 2. Decode (chat, structured output, prose) and a 16K prompt
mkdir -p ~/basalt-runs/mistral
env CUDA_DEVICE_ORDER=PCI_BUS_ID basalt-bench --model $pack --kv int8 --seed 1 --max-context 65536 \
    --gpu 1,0 --gpu-mode peer --ram-reserve-mib 2048 --logs ~/basalt-runs/mistral

# 3. How much runs from the array: "N experts on SSD (X GiB)"
grep -rh "on SSD" ~/basalt-runs/mistral
```

- `basalt-bench --community` refuses this model here: it writes no row while any expert is read from the SSD. Hence the plain bench above.
- Every GiB of RAM freed keeps about 11 more of each layer's 512 experts off the array. For a best case, run the bench from a console with the desktop and the tutor (`sudo systemctl stop open-webui`) stopped.
- More cards help mainly by taking experts off the array and out of RAM. Peer mode takes up to six cards.
- For scale, a [community run](https://basaltllm.com/community/) with two 5060 Ti 16 GB cards on PCIe 5.0 x8 and 64 GB of RAM, so nothing on the SSD, decoded 157 tok/s.

### Benchmarks

Basalt's own community preset makes the numbers comparable with [other people's runs](https://basaltllm.com/community/). The bench starts its own engine, so stop the server first. `CUDA_VISIBLE_DEVICES` picks the cards, main card first. `--submitter` is only a label in the result file; nothing is uploaded:

```fish
sudo systemctl stop basalt llama-server
mkdir -p ~/basalt-runs
set pack /models/basalt/Qwen4-35B-A3B-NVFP4.basalt
env CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES=1,0 basalt-bench --community --submitter llama --model $pack --community-dir ~/basalt-runs   # 5070 + 5060 Ti peer
env CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES=1   basalt-bench --community --submitter llama --model $pack --community-dir ~/basalt-runs   # 5070 alone
env CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES=0   basalt-bench --community --submitter llama --model $pack --community-dir ~/basalt-runs   # 5060 Ti alone (x1)
```

### Notes
- Keep the packs on the SSD array: `llm.modelDir` must be the array's mount point. Qwen4 reads n-gram rows from it on every token, and Flash-Next reads the experts that don't fit in RAM. Paths above assume `/models`.
- To go back to llama-server as the default, set `basalt.autostart = false` and rebuild ([what moves with it](#which-engine-is-the-default)).
- The release is built for Ubuntu. Here its binaries are patched for NixOS, and the server runs on nixpkgs' Python with nixpkgs' package versions rather than upstream's exact pins. To update Basalt, change `version` and `hash` in `modules/basalt/package.nix`.

## Model storage (optional SATA SSD array)

Two spare SATA SSDs striped together (RAID 0) read at roughly 1 GB/s, about twice one drive. That speeds up model loading and any expert streaming that spills to disk. Capacity is twice the smaller drive (two 240/250 GB drives give about 480 GB). If one drive dies the array is lost, which is fine for model files: they re-download.

**One-time setup.** This **erases both SSDs**:

```sh
# 1. Identify the two SSDs (NOT the system disk). Note their by-id names.
lsblk -o NAME,SIZE,MODEL,SERIAL
ls -l /dev/disk/by-id/ | grep -v part

A=/dev/disk/by-id/ata-FIRST_SSD
B=/dev/disk/by-id/ata-SECOND_SSD

# 2. Stop the model services
sudo systemctl stop llama-server llama-model-fetch

# 3. Create the striped array (512 KiB chunks suit ~2 MB expert reads)
sudo wipefs -a $A $B
sudo nix shell nixpkgs#mdadm --command \
  mdadm --create /dev/md/models --level=0 --raid-devices=2 --chunk=512 $A $B

# 4. Filesystem, labelled "models" (the config mounts it by this label)
sudo mkfs.ext4 -L models -m 0 /dev/md/models

# 5. Copy across any models already downloaded
sudo mount /dev/md/models /mnt && sudo cp -a /opt/models/. /mnt/ && sudo umount /mnt
```

Then set `modelArray = true` in `settings.nix` → `llm`, commit and rebuild. Check it:

```sh
cat /proc/mdstat                    # md127 : active raid0 ...
findmnt /opt/models                 # mounted from /dev/md127
sudo dd if=/dev/md/models of=/dev/null bs=4M count=1000 iflag=direct   # ~1 GB/s
```

The old copies on the system disk are now hidden under the mount. To free that space:
```sh
sudo systemctl stop llama-server
sudo umount /opt/models && sudo rm -rf /opt/models/* && sudo mount /opt/models
sudo systemctl start llama-server
```

The mount uses `nofail`, so the box still boots if the array is missing. The model services wait for the mount (`RequiresMountsFor`), so nothing downloads onto the system disk by mistake.

## Coding agents

The coding-agent CLIs (goose, crush, Antigravity, Grok, Claude Code, OpenCode 2, Mistral Vibe) come with [desktop-config](https://github.com/SamAltmaniac/desktop-config#coding-agents), on llama and the laptop. The list, numtide's binary cache and how to add one are in its `agents.nix` and README. To update the agents without touching the desktop:

```fish
nix flake update desktop-config/llm-agents
```

## OpenCode (agent from your phone)

`settings.opencode` runs [OpenCode 2](https://opencode.ai) as an always-on agent server on this box, using the local model, so the **OpenCode** app for iPhone/iPad (free, by Anomaly, iOS 26+) can drive it: start sessions in a repo, watch it work, read diffs and approve tool calls. The agent runs as your user, in your home folder, with your tools. Nothing goes to a cloud model unless you add one.

What `modules/opencode.nix` sets up:

- `opencode` (OpenCode 2; numtide's `opencode2` package under its upstream name) and `opencode-pair`.
- The `opencode` service: `opencode serve --service` as your user on `127.0.0.1:49374`. It is your OpenCode "background service", so `opencode` in a terminal attaches to the same server and sessions as the phone. Its password is generated once and kept in `~/.config/opencode/service.json`.
- `/etc/opencode/opencode.json` with two providers: `llama` (llama-server, `:8080`, model `settings.llm.model`) and `basalt` (`:8081`, when Basalt is enabled). The default model is whichever engine starts at boot; switch per session in the app. Only one engine runs at a time, so pick the one that is running. The API key is copied for your user to `/var/lib/opencode/llm-key` at boot.
- Tailscale HTTPS at `https://llama.<tailnet>.ts.net:4096`, your Tailscale devices only (not Funnel).

### Pairing the phone

It needs an agents flake new enough to have `opencode2`. If the rebuild says that's missing:

```fish
nix flake update desktop-config/llm-agents
sudo nixos-rebuild switch --flake .#llama
```

1. On the phone: Tailscale on, then install **OpenCode** from the App Store.
2. On llama: `opencode-pair`. It prints a one-time link and a QR code (valid 5 minutes, works once).
3. In the app, scan the QR code (or paste the link into the server address field).

The phone stays signed in until the server password changes. To sign every device out: `opencode service set password (openssl rand -base64 32)` then `sudo systemctl restart opencode`.

Check it: `systemctl status opencode opencode-tailscale-serve`, `opencode service status`, `tailscale serve status`.

### Notes

- Stop it with `sudo systemctl stop opencode`, not `opencode service stop` (systemd restarts it).
- `opencode pair --remote` would expose the server to the internet through OpenCode's public relay. Not needed with Tailscale; don't.
- Settings in `/etc/opencode/opencode.json` win over `~/.config/opencode/opencode.json`. Add MCP servers, agents or a cloud provider via `settings.opencode.extraConfig`.
- `httpsPort = null` keeps it on localhost only; then pair over `ssh -L 49374:127.0.0.1:49374 llama` and plain `opencode pair`.

## Tuning (settings.nix → `llm`)

- Per-model flags go in that profile's `args`. For example, the `qwen4-35b` profile notes how to move the n-gram table to a GPU (`--override-tensor per_layer_token_embd=CUDA0`, the 5060 Ti here). Only try it with a smaller quant: at Q5 the table won't fit beside the layers. Any `--override-tensor` turns `--fit`'s placement off.
- `devices`: which cards llama-server uses, in order, by `nvidia-smi` index (see *Card names and order*). Fastest link first.
- `tensorSplit`: a manual split, one number per card in `devices` order, e.g. `"11,15"`. Leave it `null` to let `--fit` decide. Setting it turns `--fit`'s placement off.
- `context`: per model. Qwen4 keeps a KV cache in only 10 of its 40 layers, so 128k is cheap.
- `gpus.powerLimits`: per-card power caps in watts, keyed by PCI bus ID, set at boot by the `gpu-power-limit` service. Get the IDs and allowed range with `nvidia-smi --query-gpu=index,name,pci.bus_id,power.default_limit,power.min_limit,power.max_limit --format=csv`. Token generation is memory-bound, so a modest cap (e.g. 5070 at 200 W, 5060 Ti at 150 W) costs a few percent of tok/s; prompt processing slows a bit more. Empty (the default) = stock.
- `extraArgs`: anything else for every model. For example, `[ "--fit-target" "2048,1024" ]` leaves 2 GB free on the first card in `devices` (the 5070, which also runs the desktop) instead of 1 GB. Or MTP/speculative flags once they're documented for Qwen4.

## Gotchas

**Desktop VRAM on the 5070.** `--fit` measures free VRAM when llama-server starts, which can be before anyone logs in. X, Firefox and other GPU apps on the 5070 then use some of the 1 GB it left spare. If the log shows CUDA out-of-memory errors on the 5070 after you open apps, raise its margin with `--fit-target` (see Tuning) and restart llama-server.

**The second card's slot.** Layer splitting only passes small activations between cards, so a PCIe x1 riser barely affects generation speed. It does slow model loading, and prompt processing when experts are kept in RAM (they're copied to a GPU for each batch). If the board has both, use a PCIe 3.0 x1 slot rather than 2.0: it's twice as fast. Give a riser its own PSU cable rather than a daisy-chained one.

**RAM.** 32 GB is shared between the memory-mapped n-gram table, any experts `--fit` keeps in RAM, and the OS. Cold rows of the table simply stay on disk.

**Power.** Stock limits are 250 W (5070) and 180 W (5060 Ti). Inference rarely holds both at the limit at once, because a layer split runs the cards one after the other. Caps are in Tuning.
