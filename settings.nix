# Everything machine-specific lives here. Edit this file before installing.
{
  hostName = "llama";
  timeZone = "Australia/Sydney";

  user = {
    name = "eric";
    # Public keys allowed to SSH in as the user.
    sshKeys = [
      # "ssh-ed25519 AAAA... you@laptop"
    ];
    # Used until you run `passwd`. Change it.
    initialPassword = "changeme";
  };

  # Install target. Use the stable by-id path: `ls -l /dev/disk/by-id/`
  disk = "/dev/disk/by-id/CHANGE-ME";

  pascal = {
    # PCI vendor:device IDs bound to vfio-pci at boot, so the host's open
    # NVIDIA driver never touches the 1070s. Find them with:
    #   lspci -nn | grep -i nvidia
    # 10de:1b81 = GTX 1070, 10de:10f0 = its HDMI audio function.
    # The 5070 has a different ID, so it stays on the host.
    vfioIds = [ "10de:1b81" "10de:10f0" ];

    # PCI addresses of each 1070 AND its audio function (.0 and .1),
    # from `lspci -D | grep -i nvidia`. These are placeholders.
    pciDevices = [
      "0000:03:00.0" "0000:03:00.1"
      "0000:04:00.0" "0000:04:00.1"
      "0000:05:00.0" "0000:05:00.1"
      "0000:06:00.0" "0000:06:00.1"
    ];

    # Per-card power cap for the 1070s, in watts, applied in the VM at boot
    # (nvidia-smi -pl). Stock is 150 W. Inference is mostly memory-bound, so
    # ~100 W costs only a few % tok/s for ~1/3 less power and heat. The allowed
    # range is per-card BIOS (usually ~75-170 W): check with
    #   ssh root@10.77.0.2 nvidia-smi -q -d POWER
    # null = leave at stock.
    powerLimitWatts = 100;

    # VFIO pins all guest RAM. rpc-server only stages tensors, so keep it small.
    memMiB = 4096;
    vcpu = 4;

    # Point-to-point link between host and guest (tap interface "vm-pascal").
    hostAddr = "10.77.0.1";
    guestAddr = "10.77.0.2";
    rpcPort = 50052;
  };

  llm = {
    modelDir = "/opt/models";

    # Model: Qwen4-35B-A3B (35B total / 3B active MoE, + 20B n-gram embedding
    # + 2B MTP; HF lists it as "56B"). Unsloth Dynamic GGUFs:
    #   https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF
    #
    # Quant         file    ≈ on GPUs*   notes
    # UD-Q4_K_XL    36.2 GB  ~23 GB      lots of context headroom
    # UD-Q5_K_XL    43.2 GB  ~28 GB      ← default: near-lossless, ~14 GB spare for KV
    # UD-Q6_K_XL    52.2 GB  ~34 GB      >50 GB, so probably split into parts
    #                                    (fetch service only downloads one file)
    # Q8_0          60.0 GB  ~39 GB      no realistic room for context
    # * Estimate: the files include the 20B n-gram table, which llama.cpp keeps
    #   in host RAM / mmap, so roughly 60-65% of each file goes to VRAM. The
    #   llama-server load log shows the real split; check it on first start.
    #
    # - MTP is built into every quant ("MTP (optional) is built into every
    #   quant"), so skip the separate "MTP Q8_0" (2.01 GB) file.
    # - The model card shows labels and sizes, not exact filenames. This
    #   follows Unsloth's usual naming; check the Files tab. If the GGUF sits in
    #   a subfolder, include it, e.g. "UD-Q5_K_XL/Qwen4-...gguf". The download
    #   keeps the folder, so the model path still matches.
    # - Unsloth's card says the n-gram ("Engram") table can be offloaded to SSD.
    #   llama.cpp gets the same effect by memory-mapping it, so its rows page
    #   into RAM only as tokens use them.
    hfRepo = "unsloth/Qwen4-35B-A3B-GGUF";
    hfFile = "Qwen4-35B-A3B-UD-Q5_K_XL.gguf";

    port = 8080;
    # Cheap: only 10 of the 40 layers keep a KV cache (2 KV heads, dim 256),
    # ~20 KB/token at f16, about half that with the q8_0 cache used here.
    contextSize = 131072;

    # The n-gram table (`per_layer_token_embd`) stays in host RAM (mmap) by
    # default. At Q5 it's roughly 13-18 GB (estimate), more than the 5070's
    # ~11 GB usable VRAM, so leave this false unless you drop to a smaller quant
    # and the load log shows the table would fit.
    ngramTableOnGpu = false;

    # null = llama.cpp splits by free memory across RPC0..RPC3 (1070s) then
    # CUDA0 (5070). Or e.g. "20,20,20,20,20".
    tensorSplit = null;

    extraArgs = [ ];
  };

  remote = {
    # How llama-server (API + chat UI) is reachable beyond the LAN, via Tailscale:
    #   "funnel"  - public HTTPS at https://<hostName>.<tailnet>.ts.net,
    #               reachable by anyone; the API key below is the gate
    #   "tailnet" - same HTTPS URL, but only your own Tailscale devices
    #   null      - Tailscale runs, nothing is exposed through it
    expose = "funnel";

    # API keys for llama-server, one per line, kept on the machine and NEVER in
    # this repo. If the file is missing, a random key is generated at boot.
    # Read it with: sudo cat /var/lib/llama-secrets/api-keys
    # The key is required on the LAN port too. null = no key (tailnet/LAN only).
    apiKeyFile = "/var/lib/llama-secrets/api-keys";

    # Grafana monitoring dashboard, via Tailscale on port 8443:
    #   https://<hostName>.<tailnet>.ts.net:8443  ("funnel" | "tailnet" | null)
    # Protected by Grafana's own login (user admin; password generated on the
    # machine: sudo cat /var/lib/grafana-secrets/admin-password).
    # Also on the LAN at http://<hostName>:3000.
    dashboard = "funnel";
  };
}
