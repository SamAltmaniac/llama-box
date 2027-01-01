# Future notes

Plans that aren't built yet. Each section says what would need to change in the config.

## Done: GTX 1070s replaced by an RTX 5060 Ti (Dec 2026)

The four 1070s, their microVM, the legacy 580 driver and llama.cpp RPC are gone. Both cards now sit on the host with the open driver, and Basalt places each model over them. The old layout is in the git history if it's ever needed again.

## Adding more cards

Basalt only runs on Blackwell (RTX 50 series), so any new card has to be one. It goes on the host with the same open driver; add its `nvidia-smi` index to a model's `gpu` list in `settings.basalt.models`. In peer mode only activations cross a riser's link, so lanes matter little while answering; they mainly slow model loading.

| Card | VRAM | CUDA arch | Config change |
|---|---|---|---|
| Another RTX 5060 Ti 16 GB | 16 GB | `sm_120` | its index in `gpu` |

- **VRAM target:** Qwen4's experts already fit on the two cards. A third 16 GB card (44 GB total) mainly helps Mistral 5 Nano, whose experts take about 46 GiB, by taking them off the array and out of RAM.
- **Power:** add each card to `settings.gpus.powerLimits` if the PSU is tight. Check the PSU's 12 V capacity and give each riser its own cable.
- **Avoid 8 GB cards.** They add little next to 12–16 GB ones.

## Power-limiting the 5070 (and the 5060 Ti)

**Optional now.** The whole box draws far less than the old five-card setup, so caps are mainly for heat and noise.

- Stock board power: 5070 about **250 W**, 5060 Ti about **180 W**. Token generation is mostly limited by memory bandwidth, so a cap mainly lowers the core clock:
  - generation (decode) speed should drop only a few percent;
  - prompt processing (prefill) is compute-bound, so it slows more, maybe 10–15% at ~80% of stock.
- **Suggested start:** 5070 at 200 W, 5060 Ti at 150 W. Compare tok/s and prefill speed in Grafana's LLM row before and after.
- **Config:** `settings.gpus.powerLimits`, keyed by PCI bus ID (see the README's Tuning section).
