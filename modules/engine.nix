# Basalt's address and default model, for everything on the box that needs
# "the LLM" (tutor, diary, Story Time, Maths Time, the bar's llm dot).
#
# Not a NixOS module; use it as
#   engine = import ../engine.nix { inherit lib settings; };
{ lib, settings }:
{
  name = "Basalt";
  unit = "basalt.service";
  port = settings.basalt.port;
  # The first pack in the list, which Basalt loads when it starts.
  model = (lib.head settings.basalt.models).alias;
}
