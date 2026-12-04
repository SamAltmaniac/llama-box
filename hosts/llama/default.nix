{ config, lib, pkgs, inputs, settings, ... }:
let
  p = settings.pascal;
in
{
  imports = [
    ./hardware.nix
    ./disko.nix
    ../../modules/llama-server.nix
  ];

  networking.hostName = settings.hostName;
  time.timeZone = settings.timeZone;
  i18n.defaultLocale = "en_AU.UTF-8";

  # ---------------------------------------------------------------- nixpkgs
  nixpkgs.config = {
    allowUnfree = true;
    # Host-side CUDA builds target the RTX 5070 only (Blackwell, sm_120).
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

  # VFIO: grab the 1070s before any GPU driver can. The open NVIDIA driver
  # can't drive Pascal anyway, but this keeps them clean for passthrough.
  boot.kernelParams = [
    "amd_iommu=on"
    "iommu=pt"
    "vfio-pci.ids=${lib.concatStringsSep "," p.vfioIds}"
  ];
  boot.initrd.kernelModules = [ "vfio_pci" "vfio" "vfio_iommu_type1" ];
  boot.extraModprobeConfig = ''
    softdep nvidia pre: vfio-pci
  '';

  # ------------------------------------------------- RTX 5070 (open driver)
  hardware.graphics.enable = true;
  services.xserver.videoDrivers = [ "nvidia" ];
  hardware.nvidia = {
    # Blackwell only works with the open kernel modules.
    open = true;
    package = config.boot.kernelPackages.nvidiaPackages.production;
    modesetting.enable = true;
    nvidiaPersistenced = true;
  };

  # ------------------------------------------- local display: XMonad on 5070
  services.xserver = {
    enable = true;
    windowManager.xmonad = {
      enable = true;
      enableContribAndExtras = true;
    };
  };
  services.displayManager.defaultSession = "none+xmonad";

  # --------------------------------------------------------------- network
  networking.useNetworkd = true;
  systemd.network.enable = true;
  systemd.network.networks = {
    "10-lan" = {
      matchConfig.Name = "en*";
      networkConfig.DHCP = "yes";
    };
    # Point-to-point link to the Pascal microVM.
    "20-vm-pascal" = {
      matchConfig.Name = "vm-pascal";
      address = [ "${p.hostAddr}/24" ];
      networkConfig.ConfigureWithoutCarrier = true;
    };
  };

  networking.firewall = {
    enable = true;
    trustedInterfaces = [ "vm-pascal" ];
    allowedTCPPorts = [ 22 settings.llm.port ];
  };

  # ------------------------------------------------------- 1070 microVM
  microvm.vms.pascal = {
    evaluatedConfig = inputs.self.nixosConfigurations.pascal;
    autostart = true;
  };

  # ------------------------------------------------------------ users/ssh
  users.users.${settings.user.name} = {
    isNormalUser = true;
    extraGroups = [ "wheel" "video" "kvm" ];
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
    (writeShellScriptBin "iommu-groups" (builtins.readFile ../../scripts/iommu-groups.sh))
  ];

  system.stateVersion = "26.11";
}
