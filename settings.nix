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

    # true = mount a RAID 0 array of SATA SSDs (filesystem label "models") at
    # modelDir. Create the array once first: see README, "Model storage".
    modelArray = false;

    # Which entry of `models` llama-server runs. Switch by changing this and
    # rebuilding; the GGUF is downloaded on first use into modelDir/<name>/.
    model = "qwen4-35b";

    # Model profiles. Sizes are from the Hugging Face file lists (Dec 2026).
    #   repo     Hugging Face repo
    #   include  download patterns (a whole subfolder for split GGUFs)
    #   file     the GGUF to load (first part, for split files)
    #   context  context size for this model
    #   args     extra llama-server flags for this model only
    models = {
      # Qwen4-35B-A3B: 35B total / 3B active MoE, + 20B n-gram embedding + 2B MTP.
      # UD-Q5_K_XL = 43.2 GB in two parts; ~28 GB goes to VRAM (estimate). The
      # n-gram table (per_layer_token_embd) stays memory-mapped in host RAM.
      # MTP is built into every quant. Other quants: UD-Q4_K_XL 36.2 GB,
      # UD-Q6_K_XL 52.2 GB, Q8_0 60 GB (too big for the GPUs with context).
      qwen4-35b = {
        repo = "unsloth/Qwen4-35B-A3B-GGUF";
        include = [ "UD-Q5_K_XL/*" ];
        file = "UD-Q5_K_XL/Qwen4-35B-A3B-UD-Q5_K_XL-00001-of-00002.gguf";
        # Cheap: only 10 of 40 layers keep a KV cache (2 KV heads, dim 256).
        context = 131072;
        # To put the n-gram table on the 5070 (only with a smaller quant, after
        # checking sizes in the load log):
        #   [ "--override-tensor" "per_layer_token_embd=CUDA0" ]
        args = [ ];
      };

      # Inkling 2 Mini (Thinking Machines, Nov 2026, Apache 2.0): looped MoE,
      # 26.4B total / 3.4B active; middle 12 layers run 3x per token.
      # Q8_0 = 27.8 GB, all on the GPUs. Use ggml-org's GGUF: Unsloth's
      # root-folder files use a looped layout only their llama.cpp fork loads.
      inkling-2-mini = {
        repo = "ggml-org/Inkling-2-Mini-GGUF";
        include = [ "Inkling-2-Mini-Q8_0.gguf" ];
        file = "Inkling-2-Mini-Q8_0.gguf";
        context = 65536;
        args = [ ];
      };

      # Gemma 4 26B-A4B (Google, Apache 2.0): MoE, 25.2B total / 3.8B active,
      # 128 experts (8 + 1 shared), up to 256K context. Q8_0 = 26.9 GB.
      gemma-4-26b = {
        repo = "unsloth/gemma-4-26B-A4B-it-GGUF";
        include = [ "gemma-4-26B-A4B-it-Q8_0.gguf" ];
        file = "gemma-4-26B-A4B-it-Q8_0.gguf";
        context = 131072;
        args = [ ];
      };

      # Muse Glimmer 30B (Meta, Aug 2026, Apache 2.0): DENSE 29.6B, agent/tool
      # tuned. Every token reads all weights, so expect ~10 tok/s on this box.
      # UD-Q6_K_XL = 26.3 GB, leaving room for its (larger, dense) KV cache.
      muse-glimmer-30b = {
        repo = "unsloth/Muse-Glimmer-30B-GGUF";
        include = [ "Muse-Glimmer-30B-UD-Q6_K_XL.gguf" ];
        file = "Muse-Glimmer-30B-UD-Q6_K_XL.gguf";
        context = 32768;
        args = [ ];
      };
    };

    port = 8080;

    # null = llama.cpp splits by free memory across RPC0..RPC3 (1070s) then
    # CUDA0 (5070). Or e.g. "20,20,20,20,20".
    tensorSplit = null;

    # Extra llama-server flags for every model.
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
