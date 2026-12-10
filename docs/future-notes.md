# Future notes

Plans that aren't built yet. Each section says what would need to change in the config.

## Done: GTX 1070s replaced by an RTX 5060 Ti (Dec 2026)

The four 1070s, their microVM, the legacy 580 driver and llama.cpp RPC are gone. Both cards now sit on the host with the open driver, and llama-server's `--fit` places layers by free VRAM. The old layout is in the git history if it's ever needed again.

## Adding more cards

Any further NVIDIA card from Turing (RTX 20) onwards works with the same open driver, on the host, with no VM. Riser lanes barely matter for a layer split; they mainly slow model loading and prompt processing when experts are kept in RAM.

| Card | VRAM | CUDA arch | Config change |
|---|---|---|---|
| Another RTX 5060 Ti 16 GB | 16 GB | `sm_120` | none |
| RTX 3060 12 GB (used) | 12 GB | `sm_86` | add `"8.6"` to `nixpkgs.config.cudaCapabilities` in `hosts/llama/default.nix`; roughly doubles the llama.cpp build time |
| RTX 4060 Ti 16 GB | 16 GB | `sm_89` | add `"8.9"`, same build-time cost |

- **VRAM target:** a third 16 GB card (44 GB total) should hold every layer of Qwen4-35B-A3B at Q5, with no experts in RAM (estimate; the n-gram table stays in RAM either way).
- **Power:** add each card to `settings.gpus.powerLimits` if the PSU is tight. Check the PSU's 12 V capacity and give each riser its own cable.
- **Avoid 8 GB cards.** They add little next to 12–16 GB ones.

## Power-limiting the 5070 (and the 5060 Ti)

**Optional now.** The whole box draws far less than the old five-card setup, so caps are mainly for heat and noise.

- Stock board power: 5070 about **250 W**, 5060 Ti about **180 W**. Token generation is mostly limited by memory bandwidth, so a cap mainly lowers the core clock:
  - generation (decode) speed should drop only a few percent;
  - prompt processing (prefill) is compute-bound, so it slows more, maybe 10–15% at ~80% of stock.
- In a layer split the cards run one after another, so neither stays near its limit for long. A cap mostly trims prefill peaks and power spikes.
- **Suggested start:** 5070 at 200 W, 5060 Ti at 150 W. Compare tok/s and prefill speed in the `llama-server` log (or the Grafana LLM row) before and after.
- **Config:** `settings.gpus.powerLimits`, keyed by PCI bus ID (see the README's Tuning section).
