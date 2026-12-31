# Sketchbook: a plain drawing app for a Wacom pen (or the trackpad), plus the
# Wacom tablet driver. The dock's ✏️ Sketch button runs `kid-open sketch`.
#
# Why not just Tux Paint (🎨 Paint)? Tux Paint is a busy toy box of stamps,
# magic tools and sounds, it draws at one fixed width whatever the pen
# pressure, and saving and opening go through its own picture chooser.
# This is the other end: one white page, eight crayon colours, three pen sizes,
# a rubber, undo and page arrows. Pressing harder draws thicker, the pen's
# rubber end rubs out, and every page saves itself to
# ~/Pictures/Sketchbook/page-<date>.png with nothing to name or manage.
# The app is ./sketchbook.py (Python, GTK 3, cairo; no OpenGL needed).
#
# Its show-and-tell button opens the tutor's Show and Tell mode
# (modules/show-and-tell on llama), which fetches the page through
# modules/kid-remote. Off with `showAndTell = false;` in hosts/kidbook/settings.nix.
{ config, lib, pkgs, settings, ... }:
let
  tablet = settings.tablet or { };
  touch = tablet.touch or false;

  showUrl = "${lib.removeSuffix "/" settings.tutorUrl}/?model=showtell";

  sketchbook = pkgs.stdenvNoCC.mkDerivation {
    pname = "kid-sketchbook";
    version = "1";
    src = ./sketchbook.py;
    dontUnpack = true;
    nativeBuildInputs = [ pkgs.wrapGAppsHook3 pkgs.gobject-introspection ];
    buildInputs = [
      pkgs.gtk3
      (pkgs.python3.withPackages (ps: [ ps.pygobject3 ps.pycairo ]))
    ];
    installPhase = ''
      install -Dm755 $src $out/bin/sketchbook
      patchShebangs $out/bin/sketchbook
    '';
    preFixup = lib.optionalString (settings.showAndTell or true) ''
      gappsWrapperArgs+=(--set SKETCHBOOK_SHOW_URL ${lib.escapeShellArg showUrl})
    '';
    meta.mainProgram = "sketchbook";
  };
in
{
  # xf86-input-wacom (plus xsetwacom) for Wacom tablets, Intuos included.
  # libinput would also give pressure; the Wacom driver lets us switch the
  # touch surface off and tune the pen with xsetwacom.
  services.xserver.wacom.enable = true;

  # Intuos models with touch (the "Pen & Touch" ones) also act as a big
  # trackpad, which moves the pointer under her hand while she draws.
  # Off unless settings.tablet.touch = true. Applies whenever it's plugged in.
  services.xserver.inputClassSections = lib.mkIf (!touch) [
    ''
      Identifier "kidbook: Wacom touch off"
      MatchDriver "wacom"
      MatchProduct "Finger|Touch"
      Option "Touch" "off"
    ''
  ];

  environment.systemPackages = [ sketchbook pkgs.xf86_input_wacom ];
}
