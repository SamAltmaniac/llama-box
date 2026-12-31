{
  description = "llama: RTX 5070 + RTX 5060 Ti box serving local LLMs with llama.cpp";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.11";

    disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    # The desktop (XMonad, Xmobar, Rofi, Ghostty...), shared by llama and the
    # laptop. Pull in changes with `nix flake update desktop-config`.
    desktop-config.url = "github:SamAltmaniac/desktop-config";

    # llama.cpp master: Qwen4 (arch "qwen4exp") support is newer than the
    # nixpkgs llama-cpp package. Bump with `nix flake update llama-cpp`.
    llama-cpp = {
      url = "github:ggml-org/llama.cpp";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    # Coding-agent CLIs (goose, crush, ...). No `follows`: it is built and
    # cached against its own pinned nixpkgs-unstable, and following our
    # stable nixpkgs would miss the binary cache (and can break).
    # Bump with `nix flake update llm-agents`.
    llm-agents.url = "github:numtide/llm-agents.nix";
  };

  outputs =
    { self, nixpkgs, disko, llama-cpp, ... }@inputs:
    let
      system = "x86_64-linux";
      settings = import ./settings.nix;
      laptopSettings = import ./hosts/laptop/settings.nix;
      specialArgs = { inherit inputs settings; };
    in
    {
      # Bare metal: RTX 5070 (display + CUDA) and RTX 5060 Ti (CUDA), both on
      # the open NVIDIA driver; llama-server, desktop, monitoring.
      nixosConfigurations.llama = nixpkgs.lib.nixosSystem {
        inherit system specialArgs;
        modules = [
          disko.nixosModules.disko
          ./hosts/llama
        ];
      };

      # The coding laptop (Dell Precision 5680, RTX 2000 Ada): llama's
      # desktop and shell on Intel graphics with NVIDIA PRIME offload. Named
      # by its hostName ("laptop"); see docs/laptop.md.
      nixosConfigurations.${laptopSettings.hostName} = nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs = {
          inherit inputs;
          settings = laptopSettings;
        };
        modules = [
          disko.nixosModules.disko
          ./hosts/laptop
        ];
      };

      # A child's laptop (2012 Retina MacBook Pro) for the voice tutor on
      # llama. Its own settings file; see docs/kidbook.md.
      nixosConfigurations.kidbook = nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs = {
          inherit inputs;
          settings = import ./hosts/kidbook/settings.nix;
        };
        modules = [
          disko.nixosModules.disko
          ./hosts/kidbook
        ];
      };

      # Installer USB for kidbook with working Wi-Fi (the stock ISO lacks the
      # Broadcom firmware, and the Mac has no Ethernet port). Build on llama:
      #   nix build .#kidbook-installer
      nixosConfigurations.kidbook-installer = nixpkgs.lib.nixosSystem {
        inherit system;
        modules = [ ./hosts/kidbook/installer.nix ];
      };
      packages.${system}.kidbook-installer =
        self.nixosConfigurations.kidbook-installer.config.system.build.isoImage;
    };
}
