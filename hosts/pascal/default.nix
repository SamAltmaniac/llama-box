# MicroVM that owns the four GTX 1070s (VFIO passthrough) and exposes them
# to the host's llama-server through ggml-rpc-server.
{ config, lib, pkgs, inputs, settings, ... }:
let
  p = settings.pascal;
  mac = "02:00:00:4c:4d:02";

  llama = pkgs.llamaPackages.llama-cpp.override {
    useCuda = true;
    useRpc = true;
    useWebUi = false;
    # Pascal (sm_61) was dropped in CUDA 13; 12.9 is the last that has it.
    cudaPackages = pkgs.cudaPackages_12_9;
  };
in
{
  nixpkgs.hostPlatform = "x86_64-linux";
  nixpkgs.config = {
    allowUnfree = true;
    cudaCapabilities = [ "6.1" ];
  };
  nixpkgs.overlays = [ inputs.llama-cpp.overlays.default ];

  networking.hostName = "pascal";
  time.timeZone = settings.timeZone;

  microvm = {
    hypervisor = "qemu";
    vcpu = p.vcpu;
    mem = p.memMiB;
    interfaces = [{
      type = "tap";
      id = "vm-pascal";
      inherit mac;
    }];
    devices = map (path: { bus = "pci"; inherit path; }) p.pciDevices;
    # Share the host's store instead of building a store image each rebuild.
    shares = [{
      proto = "virtiofs";
      tag = "ro-store";
      source = "/nix/store";
      mountPoint = "/nix/.ro-store";
    }];
  };

  # ----------------------------------------- 1070s: proprietary 580 driver
  hardware.graphics.enable = true;
  services.xserver.videoDrivers = [ "nvidia" ]; # enables the module, no X
  hardware.nvidia = {
    package = config.boot.kernelPackages.nvidiaPackages.legacy_580;
    open = false; # Pascal has no GSP, so no open modules
    nvidiaPersistenced = true;
    nvidiaSettings = false;
  };

  # --------------------------------------------------------------- network
  networking.useNetworkd = true;
  systemd.network.networks."10-host" = {
    matchConfig.MACAddress = mac;
    address = [ "${p.guestAddr}/24" ];
  };
  networking.firewall.allowedTCPPorts = [ 22 p.rpcPort 9835 ];

  # ------------------------------------------------------- power cap (1070s)
  # Limits reset on every driver load, so apply them at boot, before
  # rpc-server starts handing the cards out.
  systemd.services.nvidia-power-limit = lib.mkIf (p.powerLimitWatts != null) {
    description = "Cap GTX 1070 power at ${toString p.powerLimitWatts} W";
    wantedBy = [ "multi-user.target" ];
    wants = [ "nvidia-persistenced.service" ];
    after = [ "nvidia-persistenced.service" ];
    before = [ "ggml-rpc-server.service" ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = "${config.hardware.nvidia.package.bin}/bin/nvidia-smi -pl ${toString p.powerLimitWatts}";
    };
  };

  # ------------------------------------------------- GPU metrics for the host
  # Scraped by Prometheus on the host over the host<->VM link.
  services.prometheus.exporters.nvidia-gpu = {
    enable = true;
    listenAddress = p.guestAddr;
  };

  # ------------------------------------------------------------ rpc-server
  systemd.services.ggml-rpc-server = {
    description = "ggml RPC server exposing the 1070s";
    wantedBy = [ "multi-user.target" ];
    wants = [ "network-online.target" ];
    after = [ "network-online.target" "nvidia-persistenced.service" ];
    serviceConfig = {
      ExecStart = lib.escapeShellArgs [
        "${llama}/bin/ggml-rpc-server"
        "--host" p.guestAddr
        "--port" (toString p.rpcPort)
      ];
      Restart = "always";
      RestartSec = 5;
      DynamicUser = true;
      SupplementaryGroups = [ "video" "render" ];
    };
  };

  # Debug access: ssh -J <user>@llama root@10.77.0.2
  services.openssh = {
    enable = true;
    settings.PasswordAuthentication = false;
  };
  users.users.root.openssh.authorizedKeys.keys = settings.user.sshKeys;

  environment.systemPackages = [ llama pkgs.pciutils ];

  system.stateVersion = "26.11";
}
