# llama-box

NixOS 26.11 flake for the LLM box: an **RTX 5070** on the host plus **four GTX 1070s** in a microVM. Together they serve Qwen4-35B-A3B with llama.cpp across 44 GB of VRAM.

## Why a VM?

Blackwell (5070) only runs on NVIDIA's *open* kernel modules. Pascal (1070) only runs on the *proprietary* ones. Both use the same module names, so one kernel can't load both drivers. The solution:

```
┌──────────── host "llama" (NixOS, driver 620 open) ────────────┐
│  RTX 5070  ── display (XMonad) + CUDA0                        │
│  llama-server :8080  --rpc 10.77.0.2:50052                    │
│        │  tap "vm-pascal" (10.77.0.1 ⇄ 10.77.0.2)             │
│  ┌─────▼──── microVM "pascal" (qemu, VFIO, driver 580) ────┐  │
│  │  4× GTX 1070 ── ggml-rpc-server :50052 (RPC0..RPC3)     │  │
│  └─────────────────────────────────────────────────────────┘  │
└───────────────────────────────────────────────────────────────┘
```

| | Host | Guest |
|---|---|---|
| Driver | `production` (620.x), open modules | `legacy_580`, proprietary |
| CUDA | 13.x, `sm_120` | 12.9 (last with Pascal), `sm_61` |
| llama.cpp | upstream master (`qwen4exp` arch) + RPC + web UI | same source, RPC server only |

The n-gram embedding table (`per_layer_token_embd`, roughly 13–18 GB at Q5, an estimate) stays in host RAM by default. llama.cpp keeps input-layer tensors on the CPU and memory-maps them, so rows page in only as tokens use them, and the lookup costs almost nothing.

## Layout

```
flake.nix               inputs: nixpkgs 26.11, disko, microvm.nix, llama.cpp
settings.nix            ← everything machine-specific; edit this
hosts/llama/            host: boot, VFIO, 5070 driver, network, VM
hosts/pascal/           guest: 1070 driver, ggml-rpc-server
modules/llama-server.nix  model download + llama-server unit
modules/desktop/        XMonad, Xmobar, Rofi, Ghostty, Firefox (LaserWave, Iosevka)
modules/remote-access.nix  Tailscale + Funnel/serve for llama-server and Grafana
modules/monitoring/     Prometheus, GPU/node exporters, Grafana + dashboard
modules/model-storage.nix  optional RAID 0 SATA SSD array for /opt/models
scripts/iommu-groups.sh
```

## 0. BIOS / UEFI

- CPU virtualisation on (**SVM / AMD-V**, or **VT-x** on Intel)
- **IOMMU** on (**AMD-Vi**, or **VT-d** on Intel)
- **Above 4G Decoding** on, **CSM** off (UEFI boot)
- Monitor cable on the **5070**

The config assumes an AMD CPU (`kvm-amd`, `amd_iommu=on`). On Intel, use `kvm-intel` in `hosts/llama/hardware.nix` and `intel_iommu=on` in `hosts/llama/default.nix`.

## 1. Boot the installer and collect IDs

Boot the NixOS 26.11 minimal ISO, then:

```sh
sudo -i
nix-shell -p git pciutils
git clone https://github.com/SamAltmaniac/llama-box /tmp/llama-box
cd /tmp/llama-box

lspci -Dnn | grep -i nvidia      # PCI addresses + vendor:device IDs
ls -l /dev/disk/by-id/           # install disk
bash scripts/iommu-groups.sh     # see "IOMMU groups" below
```

Edit `settings.nix`:
- `disk`: the `/dev/disk/by-id/...` path
- `pascal.pciDevices`: each 1070's `.0` **and** `.1` (audio) address
- `pascal.vfioIds`: normally `10de:1b81` + `10de:10f0`; check against `lspci -nn`
- `user.sshKeys`, `user.name`
- `llm.model`: which model to run, from the profiles in `llm.models`. The default is `qwen4-35b`. See *Switching models* below.

Flakes only see tracked files, so run `git add -A` after editing.

> **This repo is public.** Everything in `settings.nix` is published when you push. That includes the disk ID, the PCI layout and your SSH *public* keys, which is fine. Never put private keys, tokens or real passwords in it. `initialPassword` is only a first-boot placeholder, so change it with `passwd`.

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

Expect about **1½–3 hours** on a 4-core/8-thread desktop CPU. That's an estimate, not a measured run. Nothing unfree comes from the NixOS binary cache, and the custom CUDA targets mean llama.cpp is always compiled locally:

| Step | Compiled or downloaded | Rough time |
|---|---|---|
| llama.cpp, host (CUDA 13, sm_120, + web UI) | compiled: hundreds of CUDA kernel files | 40–75 min |
| llama.cpp, VM (CUDA 12.9, sm_61) | compiled: same again | 40–75 min |
| NVIDIA kernel modules (620 open + legacy 580) | compiled | ~10–20 min |
| CUDA toolkits 13.x + 12.9 | downloaded from NVIDIA, then patched (several GB) | ~10–20 min |
| Everything else (kernel, XMonad, microvm…) | binary cache | a few min |

The model download happens separately at first boot (`llama-model-fetch`). Q5_K_XL is about 43 GB, roughly an hour at 100 Mbps.

### Install tips

- **Keep build files off the RAM disk.** The installer's `/tmp` lives in RAM, and a CUDA build tree can fill it and fail partway. `TMPDIR=/mnt/tmp` (above) puts it on the target disk.
- **Build one derivation at a time.** With the defaults, Nix may start both llama.cpp builds together, and 16 nvcc processes can exhaust 32 GB of RAM. `--max-jobs 1` compiles them one after another, each using all cores. Use the same flag on later `nixos-rebuild` runs that rebuild llama.cpp.
- **Optional: get a working system first.** In `hosts/llama/default.nix`, comment out `../../modules/llama-server.nix` and the `microvm.vms.pascal` block. Install and reboot into a working system in about 20–30 minutes. Then restore them and run `nixos-rebuild switch --flake .#llama --sudo --max-jobs 1`. The long CUDA builds then run with the machine already usable, and you can resume if anything fails.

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

Only do this once your real `settings.nix` (disk, PCI addresses, keys) has been pushed. Otherwise it builds with the placeholders.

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

Updating llama.cpp to the latest master:

```sh
nix flake update llama-cpp && nixos-rebuild switch --flake .#llama --sudo
```

## 4. Check it's working

```sh
systemctl status microvm@pascal          # VM up?
ssh -J $USER@llama root@10.77.0.2 nvidia-smi   # four 1070s in the guest
systemctl status llama-model-fetch       # GGUF download (first use of a model, tens of GB)
journalctl -fu llama-server              # look for RPC0..RPC3 + CUDA0 and the layer split
nvidia-smi                               # 5070 on the host
curl -H "Authorization: Bearer $(sudo sed -n 2p /var/lib/llama-secrets/api-keys)" localhost:8080/v1/models
```

Web UI: `http://llama:8080`.

## Remote access (Tailscale)

The chat UI and the OpenAI-compatible API can be reached from anywhere over HTTPS at `https://llama.<your-tailnet>.ts.net`, via Tailscale, with no router ports opened. Settings in `settings.nix` → `remote`:

| `expose` | Who can reach it |
|---|---|
| `"funnel"` (default) | **anyone on the internet**. The API key is what protects it. |
| `"tailnet"` | only devices signed in to your Tailscale account |
| `null` | nothing exposed. Tailscale still runs for SSH and the like. |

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

Grafana shows every card's temperature, power, VRAM, utilisation, fan, clocks, power limit and P-state, for the 5070 on the host and the 1070s in the VM. It also shows llama-server tokens/s and requests, host CPU, CPU temperature, RAM and disk, and whether the VM and llama-server are up.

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
- `prometheus-nvidia-gpu-exporter` runs on the host (5070) and inside the VM (1070s, on `10.77.0.2:9835`).
- The node exporter covers CPU, RAM, disk, CPU temperature and systemd unit states.
- llama-server runs with `--metrics`. Prometheus scrapes it with its own key, `/var/lib/llama-secrets/metrics-key`, which is also added to the server's key list.
- Prometheus keeps 30 days of 5-second samples, on `127.0.0.1:9090` only.
- The dashboard is generated from `modules/monitoring/dashboard.nix` and provisioned read-only. Change it in the repo, or use *Save as* in Grafana for your own copy.

The Prometheus scrape and Grafana ports are LAN/localhost only. Only Grafana's login page is reachable remotely.

## Desktop (local display on the 5070)

XMonad with Xmobar, Rofi, Ghostty and Firefox, in the [LaserWave](https://github.com/Jaredk3nt/laserwave) colour scheme with Iosevka Nerd Font. It also installs Zathura (MuPDF PDF backend, LaserWave colours, the default PDF viewer), Emacs, Neovim, Zed (command `zeditor`), and fish as your login shell. Everything lives in `modules/desktop/`:

| File | What |
|---|---|
| `xmonad.hs` | window manager; NixOS compiles it at build time, so there's no `~/.xmonad` |
| `default.nix` | packages, fonts, the generated Xmobar config and its status scripts, and the links into `~/.config` |
| `ghostty.conf` | terminal (`~/.config/ghostty/config`) |
| `rofi.rasi` | launcher (`~/.config/rofi/config.rasi`) |
| `zathurarc` | PDF viewer (`~/.config/zathura/zathurarc`). Pages are recoloured dark; `Ctrl+r` toggles back to the original look. |

The files in `~/.config` are read-only links into the Nix store, recreated on every switch. **Edit the files in the repo, not in `~/.config`.**

Keys (Super = the Windows key):

| Keys | Action |
|---|---|
| `Super+Enter` | Ghostty |
| `Super+p` / `Super+Shift+p` | Rofi apps / run a command |
| `Super+Tab` | Rofi window switcher |
| `Super+f` | Firefox |
| `Super+Shift+Enter` | swap focused window into master |
| `Super+Space` | next layout (Tall → Wide → Full) |
| `Super+j` / `k`, `Super+Shift+j` / `k` | focus / move windows |
| `Super+h` / `l` | shrink / grow master |
| `Super+1..9`, `Super+Shift+1..9` | go to / send to workspace |
| `Super+b` | hide / show the bar |
| `Super+Shift+c` | close window |
| `Super+q` | restart xmonad into the latest build (after `nixos-rebuild switch`) |
| `Super+Shift+q` | log out |

The bar shows workspaces, layout and window title on the left. On the right it shows VM and llama-server status (● running / ○ stopped), 5070 utilisation and VRAM, CPU, memory, and the date.

After changing anything in `modules/desktop/`, run `nixos-rebuild switch`, then:
- **xmonad.hs:** press `Super+q`.
- **Xmobar:** `Super+q` also restarts the bar.
- **Ghostty or Rofi:** open a new window; they read their config at start.
- **Fonts:** log out and back in.
- **Login shell (fish):** takes effect at your next login.

## Switching models

`settings.llm.model` picks a profile from `settings.llm.models`:

| Profile | Model | Type | File | Notes |
|---|---|---|---|---|
| `qwen4-35b` (default) | Qwen4-35B-A3B, UD-Q5_K_XL | MoE, 3B active | 43.2 GB (2 parts) | n-gram table stays in host RAM |
| `inkling-2-mini` | Inkling 2 Mini, Q8_0 (ggml-org) | looped MoE, 3.4B active | 27.8 GB | strong for its size; all on GPUs |
| `gemma-4-26b` | Gemma 4 26B-A4B, Q8_0 | MoE, 3.8B active | 26.9 GB | all on GPUs |
| `muse-glimmer-30b` | Muse Glimmer 30B, UD-Q6_K_XL | **dense** 29.6B | 26.3 GB | agent-tuned; slower, ~10 tok/s expected |

To switch, edit the `model` line, then:
```sh
nixos-rebuild switch --flake .#llama --sudo
journalctl -fu llama-model-fetch    # first use only: downloads into /opt/models/<profile>/
```
llama-server starts by itself when the download finishes. Models already downloaded stay on disk, so switching back is instant. Delete `/opt/models/<profile>` to free space.

To add a model, copy a profile:
- `repo`: the Hugging Face repo.
- `include`: download patterns. For split GGUFs in a subfolder, use `"FOLDER/*"`.
- `file`: the GGUF to load. For split files, use the `-00001-of-0000N` part.
- `context`: context size for this model.
- `args`: extra llama-server flags for this model only.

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

## Tuning (settings.nix → `llm`)

- Per-model flags go in that profile's `args`. For example, the `qwen4-35b` profile notes how to move the n-gram table to the 5070 (`--override-tensor per_layer_token_embd=CUDA0`). At Q5 the table is likely bigger than the 5070's ~11 GB usable VRAM.
- `tensorSplit`: device order is **RPC0..RPC3 (1070s) then CUDA0 (5070)**. If unset, llama.cpp splits by free memory.
- `contextSize`: only 10 of the 40 layers keep a KV cache, so 128k is cheap.
- `pascal.powerLimitWatts` (default `100`, stock 150): per-card power cap for the 1070s, set in the VM at boot. Inference is mostly memory-bound, so this costs a few percent of tok/s. Check it with `ssh root@10.77.0.2 nvidia-smi -q -d POWER`. Set `null` for stock.
- `extraArgs`: anything else, e.g. MTP/speculative flags once they're documented for Qwen4.

## Gotchas

**IOMMU groups.** Each 1070 (with its audio function) must sit in a group with nothing the host needs. Cards on chipset-attached lanes, or behind risers and PCIe switches, may be grouped with USB, SATA or the NIC. If so, passthrough fails at VM start. The fallback is the zen kernel with the ACS override:

```nix
# hosts/llama/default.nix
boot.kernelPackages = pkgs.linuxPackages_zen;
boot.kernelParams = [ "pcie_acs_override=downstream,multifunction" ];
```

That weakens isolation between devices, which is acceptable for a home box.

**Guest RAM.** VFIO pins all of it (4 GB). Host RAM is shared between that, the n-gram table (memory-mapped, roughly 13–18 GB at Q5, paged in as used) and the OS. 32 GB is enough, and cold rows of the table simply stay on disk.

**Load time.** On start, llama-server pushes the 1070s' share of the weights (tens of GB) into the VM over virtio. The unit allows 10 minutes for this.

**Pascal kernel speed.** Qwen4's sparse-attention and DeltaNet kernels may be slow on Pascal. If generation crawls, use `tensorSplit` to put more layers on the 5070.

**rpc-server has no auth.** It only listens on the host↔VM link (10.77.0.2), which is the only place it should be exposed.
