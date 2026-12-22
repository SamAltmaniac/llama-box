# Basalt (github.com/jesdga95/basalt, MIT): a Blackwell-only engine for MoE
# models (the packs are in settings.basalt.models). Packaged from the upstream
# Linux release archive (built on Ubuntu 24.04), patched to run on NixOS:
#
# - the ELF interpreter and libstdc++ come from nixpkgs (autoPatchelfHook);
# - the CUDA runtime is linked in; libcuda.so.1 (the driver's, from
#   /run/opengl-driver/lib) and cuBLAS 13 are dlopen()ed, so both go on
#   LD_LIBRARY_PATH in the wrappers, with FFmpeg 8 for video input;
# - `basalt serve` runs the Python server with <tree>/.venv/bin/python if it
#   exists, else `python3` from PATH. The archive has no venv (upstream makes
#   one with `uv sync`), so the wrappers put a nixpkgs Python with the same
#   packages first on PATH. Versions are nixpkgs', not uv.lock's exact pins.
#
# The tree is kept whole under $out/share/basalt: the binaries find their
# data/, serve/ and tools/ from the directory above their own.
{
  lib,
  stdenv,
  fetchurl,
  autoPatchelfHook,
  makeWrapper,
  addDriverRunpath,
  cudaPackages,
  ffmpeg-headless,
  python3,
}:
let
  python = python3.withPackages (ps: with ps; [
    numpy
    jinja2
    markupsafe
    regex
    pyyaml
    tqdm
    pillow
    pypdf
    psutil
    huggingface-hub # `hf download` for the packs
  ]);

  libPath = lib.makeLibraryPath [
    (lib.getLib cudaPackages.libcublas)
    (lib.getLib ffmpeg-headless)
  ];
in
stdenv.mkDerivation (finalAttrs: {
  pname = "basalt";
  version = "0.10.0";

  # Bump: change version, then put the new hash from
  #   nix store prefetch-file <url>
  src = fetchurl {
    url = "https://github.com/jesdga95/basalt/releases/download/v${finalAttrs.version}/basalt-v${finalAttrs.version}-linux-x64.tar.gz";
    hash = "sha256-l3BiDakn0ctubT4KUjXwTzzRLUlFeug3Bg3tCDMlE5I=";
  };

  nativeBuildInputs = [ autoPatchelfHook makeWrapper ];
  buildInputs = [ stdenv.cc.cc.lib ];

  dontConfigure = true;
  dontBuild = true;
  # The binaries are stripped upstream; nixpkgs' strip would only cost time.
  dontStrip = true;

  # The server's start check refuses any package version other than
  # uv.lock's, except on distribution Pythons, where only a missing package
  # counts. It knows those by their EXTERNALLY-MANAGED file, which nixpkgs'
  # Python lacks, so treat this one the same way here.
  postPatch = ''
    substituteInPlace serve/doctor.py \
      --replace-fail "elif version and have != version and not managed:" "elif False:"
  '';

  installPhase = ''
    runHook preInstall
    mkdir -p $out/share/basalt $out/bin
    cp -r . $out/share/basalt
    for prog in basalt basalt-bench basalt-vision; do
      wrapProgram $out/share/basalt/bin/$prog \
        --prefix LD_LIBRARY_PATH : ${addDriverRunpath.driverLink}/lib:${libPath} \
        --prefix PATH : ${python}/bin
      ln -s $out/share/basalt/bin/$prog $out/bin/$prog
    done
    runHook postInstall
  '';

  passthru = { inherit python; };

  meta = {
    description = "Blackwell-only LLM inference engine (Qwen4-35B-A3B, Inkling 2 Mini, ...)";
    homepage = "https://github.com/jesdga95/basalt";
    license = lib.licenses.mit;
    platforms = [ "x86_64-linux" ];
    mainProgram = "basalt";
    sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
  };
})
