# Which engine is the default: Basalt if it starts at boot
# (settings.basalt.autostart), else llama-server. Everything on the box that
# needs "the LLM" (tutor, diary, Story Time, Maths Time, the bar's llm dot)
# takes its address and model name from here, so they follow that one switch.
#
# Not a NixOS module; use it as
#   engine = import ../engine.nix { inherit lib settings; };
{ lib, settings }:
let
  llm = settings.llm;
  basalt = settings.basalt or { enable = false; };
  isBasalt = (basalt.enable or false) && (basalt.autostart or false);
in
{
  inherit isBasalt;
  name = if isBasalt then "Basalt" else "llama-server";
  unit = if isBasalt then "basalt.service" else "llama-server.service";
  port = if isBasalt then basalt.port else llm.port;
  # Basalt: the first pack in the list, which it loads when it starts.
  # llama-server runs with --alias <profile name>.
  model = if isBasalt then (lib.head basalt.models).alias else llm.model;
}
