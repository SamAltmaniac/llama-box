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

    # Hugging Face repo + filename for the GGUF. Check the actual repo/quant
    # names once they're published — these are a best guess.
    hfRepo = "unsloth/Qwen4-35B-A3B-GGUF";
    hfFile = "Qwen4-35B-A3B-UD-Q4_K_XL.gguf";

    port = 8080;
    contextSize = 131072;

    # The n-gram embedding table (`per_layer_token_embd`) lives in host RAM by
    # default (~10 GB at Q4). Set true to move it onto the 5070 instead.
    ngramTableOnGpu = false;

    # null = llama.cpp splits by free memory across RPC0..RPC3 (1070s) then
    # CUDA0 (5070). Or e.g. "20,20,20,20,20".
    tensorSplit = null;

    extraArgs = [ ];
  };
}
