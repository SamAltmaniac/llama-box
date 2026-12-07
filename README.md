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

The n-gram embedding table (`per_layer_token_embd`, ~10 GB at Q4) stays in host RAM by default. llama.cpp keeps input-layer tensors on the CPU, and the lookup costs almost nothing.

## Layout

```
flake.nix               inputs: nixpkgs 26.11, disko, microvm.nix, llama.cpp
settings.nix            ← everything machine-specific; edit this
hosts/llama/            host: boot, VFIO, 5070 driver, XMonad, network, VM
hosts/pascal/           guest: 1070 driver, ggml-rpc-server
modules/llama-server.nix  model download + llama-server unit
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
- `llm.hfRepo` / `llm.hfFile`: the real GGUF repo and quant name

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

nixos-install --flake .#llama --no-root-passwd
cp -a /tmp/llama-box /mnt/home/llama-box   # keep the checkout, incl. .git
reboot
```

The first build compiles llama.cpp with CUDA twice (host + guest) and the 580 kernel module. On a modest CPU this can take a few hours.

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

Updating llama.cpp to the latest master:

```sh
nix flake update llama-cpp && nixos-rebuild switch --flake .#llama --sudo
```

## 4. Check it's working

```sh
systemctl status microvm@pascal          # VM up?
ssh -J $USER@llama root@10.77.0.2 nvidia-smi   # four 1070s in the guest
systemctl status llama-model-fetch       # GGUF download (first boot, tens of GB)
journalctl -fu llama-server              # look for RPC0..RPC3 + CUDA0 and the layer split
nvidia-smi                               # 5070 on the host
curl localhost:8080/v1/models
```

Web UI: `http://llama:8080`.

## Tuning (settings.nix → `llm`)

- `ngramTableOnGpu = true` moves the n-gram table to the 5070 (`-ot per_layer_token_embd=CUDA0`). This frees ~10 GB of RAM but costs 5070 space.
- `tensorSplit`: device order is **RPC0..RPC3 (1070s) then CUDA0 (5070)**. If unset, llama.cpp splits by free memory.
- `contextSize`: only 10 of the 40 layers keep a KV cache, so 128k is cheap.
- `extraArgs`: anything else, e.g. MTP/speculative flags once they're documented for Qwen4.

## Gotchas

**IOMMU groups.** Each 1070 (with its audio function) must sit in a group with nothing the host needs. Cards on chipset-attached lanes, or behind risers and PCIe switches, may be grouped with USB, SATA or the NIC. If so, passthrough fails at VM start. The fallback is the zen kernel with the ACS override:

```nix
# hosts/llama/default.nix
boot.kernelPackages = pkgs.linuxPackages_zen;
boot.kernelParams = [ "pcie_acs_override=downstream,multifunction" ];
```

That weakens isolation between devices, which is acceptable for a home box.

**Guest RAM.** VFIO pins all of it (4 GB). Host RAM is shared between that, the n-gram table (~10 GB) and the OS. If you move the table to the 5070, there's lots of headroom.

**Load time.** On start, llama-server pushes the 1070s' share of the weights (tens of GB) into the VM over virtio. The unit allows 10 minutes for this.

**Pascal kernel speed.** Qwen4's sparse-attention and DeltaNet kernels may be slow on Pascal. If generation crawls, use `tensorSplit` to put more layers on the 5070.

**rpc-server has no auth.** It only listens on the host↔VM link (10.77.0.2), which is the only place it should be exposed.
