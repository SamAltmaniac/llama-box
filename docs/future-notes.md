# Future notes

Plans that aren't built yet. Each section says what would need to change in the config.

## Replacing the 1070s with RTX 3060s, one at a time

**Key point:** the 3060 is Ampere (`sm_86`). It works with the same **open** NVIDIA driver and CUDA 13 as the 5070, so 3060s go **on the host**, not in the VM. Only the remaining 1070s need the `pascal` microVM and its proprietary 580 driver.

### Stages

| Stage | Host (open driver) | VM (580 driver) | Usable VRAM |
|---|---|---|---|
| Now | 5070 | 4× 1070 | 44 GB |
| 1 swap | 5070 + 3060 | 3× 1070 | 48 GB |
| 2 swaps | 5070 + 2× 3060 | 2× 1070 | 52 GB |
| 3 swaps | 5070 + 3× 3060 | 1× 1070 | 56 GB |
| Done | 5070 + 4× 3060 | **no VM, no RPC** | 60 GB |

llama-server copes with the mix as it is. The VM's 1070s appear as `RPC0…`, then the local cards as `CUDA0` (5070), `CUDA1…` (3060s), and layers split across all of them. When the last 1070 goes, so do the VM, the RPC network hops, the legacy 580 driver and the Pascal kernel risk for Qwen4.

### Config changes needed

1. **Each swap:** remove that 1070's two PCI addresses (`.0` and `.1`) from `settings.pascal.pciDevices`. Leave `vfioIds` alone: it only matches 1070 IDs (`10de:1b81`, `10de:10f0`), so a 3060 is never bound to VFIO or passed to the VM.
2. **Host CUDA targets:** `hosts/llama/default.nix` builds the host llama.cpp for `sm_120` only. Add `"8.6"` to `nixpkgs.config.cudaCapabilities` at the first swap. That roughly doubles the host llama.cpp build time.
3. **Host power caps:** the current cap (`pascal.powerLimitWatts`) only runs inside the VM. 3060s need a host-side `nvidia-smi -i <idx> -pl <W>` service. Stock is 170 W; start at about 130 W. Use stable GPU UUIDs or PCI addresses, not indices.
4. **Drop the VM automatically:** today, an empty `pciDevices` would still start a GPU-less VM, and llama-server would wait for RPC. Make it conditional: no 1070s means no `microvm.vms.pascal`, no `--rpc`, no `requires = microvm@pascal`, and no wait-for-RPC step.
5. **Suggested shape:** a `hostGpus` setting (CUDA archs + per-card power caps) next to `pascal`, so each swap is just editing two lists in `settings.nix` and rebuilding.

### Hardware notes

- **Buy the 12 GB 3060.** The 8 GB model is no better than a 1070 for this.
- **Power:** a 3060 is 170 W stock against 150 W for a 1070, and less once capped. Check the PSU's 12 V capacity and riser power (independent cable runs, no daisy-chaining).
- **Riser lanes barely matter.** A layer split only moves small activations between cards. x1 links mainly slow the initial model load.
- **Bigger models:** at 60 GB, Qwen4-35B-A3B at Q8_0 fits comfortably. For the Flash-Next streaming idea (`flashnext-streaming-with-1070s.md`), 3060s could hold whole layers natively, with no RPC.

## Power-limiting the 5070

**Probably worth doing, mainly for PSU headroom and heat. Don't expect efficiency gains for decoding.**

- Stock board power is about **250 W**. Token generation is mostly limited by memory bandwidth, so a cap mainly lowers the core clock:
  - generation (decode) speed should drop only a few percent;
  - prompt processing (prefill) is compute-bound, so it slows more, maybe 10–15% at ~200 W.
- In the current layer split the cards run one after another, so the 5070 spends much of each token waiting on the 1070s and seldom stays near its limit. A cap mostly trims prefill peaks and power spikes.
- The case for doing it is the whole box: 5070 at 250 W plus 4× 1070 (600 W stock, 400 W capped) plus the CPU. Spikes on a mining-style PSU and riser setup are the real risk.
- **Suggested start: 200 W (80%).** Check the allowed range with `nvidia-smi -q -d POWER`. Compare tok/s and prefill speed in the `llama-server` log before and after.
- **Config:** the same host-side power-cap service as item 3 above, with the 5070 as one entry in `hostGpus`.
