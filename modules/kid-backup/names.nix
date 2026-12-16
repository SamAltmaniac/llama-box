# Restore names for her laptop's files (`kid-backup restore drawings`).
# Shared by kidbook.nix and by llama.nix (so llama can restore them by name).
home: {
  drawings = [ "${home}/Pictures/Sketchbook" ];   # ✏️ Sketch pages
  pictures = [ "${home}/Pictures" ];
  paint = [ "${home}/.tuxpaint" ];                 # Tux Paint saves
  games = [ "${home}/.config/gcompris-qt" "${home}/.local/share/GCompris" ];
  home = [ home ];                                 # everything of hers
}
