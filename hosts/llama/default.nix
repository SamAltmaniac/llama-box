{ config, lib, pkgs, inputs, settings, ... }:
let
  nvidiaSmi = "${config.hardware.nvidia.package.bin}/bin/nvidia-smi";
  powerLimits = settings.gpus.powerLimits;
in
{
  imports = [
    ./hardware.nix
    ./disko.nix
    ../../modules/llama-server.nix
    ../../modules/desktop
    ../../modules/remote-access.nix
    ../../modules/monitoring
    ../../modules/model-storage.nix
    ../../modules/tutor
    ../../modules/stories
    ../../modules/maths
    ../../modules/journal
    ../../modules/show-and-tell
    ../../modules/clock-calendar
    ../../modules/opencode.nix
    ../../modules/basalt
  ];

  networking.hostName = settings.hostName;
  time.timeZone = settings.timeZone;
  i18n.defaultLocale = "en_AU.UTF-8";

  # ---------------------------------------------------------------- nixpkgs
  nixpkgs.config = {
    allowUnfree = true;
    # Both cards are consumer Blackwell (RTX 5070, RTX 5060 Ti): sm_120 only.
    cudaCapabilities = [ "12.0" ];
  };
  nixpkgs.overlays = [ inputs.llama-cpp.overlays.default ];

  nix.settings = {
    experimental-features = [ "nix-command" "flakes" ];
    trusted-users = [ "root" settings.user.name ];
  };
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 21d";
  };

  # ------------------------------------------------------------------- boot
  boot.loader.systemd-boot.enable = true;
  boot.loader.efi.canTouchEfiVariables = true;

  # -------------------------------- RTX 5070 + RTX 5060 Ti (open driver)
  # The 5070 drives the display and computes; the 5060 Ti only computes.
  # llama-server uses both (modules/llama-server.nix).
  hardware.graphics.enable = true;
  services.xserver.videoDrivers = [ "nvidia" ];
  hardware.nvidia = {
    # Blackwell only works with the open kernel modules.
    open = true;
    package = config.boot.kernelPackages.nvidiaPackages.production;
    modesetting.enable = true;
    # Keeps the driver loaded with no client, so power caps stick and CUDA
    # starts fast.
    nvidiaPersistenced = true;
  };

  # Optional power caps (settings.gpus.powerLimits), set at every boot.
  systemd.services.gpu-power-limit = lib.mkIf (powerLimits != { }) {
    description = "Set GPU power limits";
    wantedBy = [ "multi-user.target" ];
    after = [ "nvidia-persistenced.service" ];
    wants = [ "nvidia-persistenced.service" ];
    before = [ "llama-server.service" "basalt.service" ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = lib.mapAttrsToList
        (busId: watts: "${nvidiaSmi} -i ${busId} -pl ${toString watts}")
        powerLimits;
    };
  };

  # Local display (XMonad on the 5070) lives in modules/desktop.

  # --------------------------------------------------------------- network
  networking.useNetworkd = true;
  systemd.network.enable = true;
  systemd.network.networks."10-lan" = {
    matchConfig.Name = "en*";
    networkConfig.DHCP = "yes";
  };

  networking.firewall = {
    enable = true;
    allowedTCPPorts = [ 22 settings.llm.port ];
  };

  # ------------------------------------------------------------ users/ssh
  users.users.${settings.user.name} = {
    isNormalUser = true;
    extraGroups = [ "wheel" "video" ];
    initialPassword = settings.user.initialPassword;
    openssh.authorizedKeys.keys = settings.user.sshKeys;
  };
  security.sudo.wheelNeedsPassword = true;

  services.openssh = {
    enable = true;
    settings = {
      PermitRootLogin = "no";
      PasswordAuthentication = settings.user.sshKeys == [ ];
    };
  };

  environment.systemPackages = with pkgs; [
    git
    vim
    tmux
    htop
    pciutils
    usbutils
    nvtopPackages.nvidia
    python3Packages.huggingface-hub # `hf download ...`
    config.services.llama-box.package
  ];

  system.stateVersion = "26.11";
}
