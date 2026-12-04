{
  description = "llama: RTX 5070 host + 4x GTX 1070 microVM, serving Qwen4 via llama.cpp RPC";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.11";

    disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    microvm = {
      url = "github:microvm-nix/microvm.nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    # llama.cpp master: Qwen4 (arch "qwen4exp") support is newer than the
    # nixpkgs llama-cpp package. Bump with `nix flake update llama-cpp`.
    llama-cpp = {
      url = "github:ggml-org/llama.cpp";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs =
    { self, nixpkgs, disko, microvm, llama-cpp, ... }@inputs:
    let
      system = "x86_64-linux";
      settings = import ./settings.nix;
      specialArgs = { inherit inputs settings; };
    in
    {
      # Bare-metal host: RTX 5070 (open driver), display, llama-server.
      nixosConfigurations.llama = nixpkgs.lib.nixosSystem {
        inherit system specialArgs;
        modules = [
          disko.nixosModules.disko
          microvm.nixosModules.host
          ./hosts/llama
        ];
      };

      # MicroVM guest: 4x GTX 1070 via VFIO (legacy_580 proprietary driver),
      # runs ggml-rpc-server. Evaluated separately so it gets its own
      # nixpkgs config (CUDA 12.9, sm_61) — the host is on CUDA 13 / sm_120.
      nixosConfigurations.pascal = nixpkgs.lib.nixosSystem {
        inherit system specialArgs;
        modules = [
          microvm.nixosModules.microvm
          ./hosts/pascal
        ];
      };
    };
}
