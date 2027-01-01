# The LLM's API key (settings.remote.apiKeyFile). Basalt, OpenCode, the
# tutor and Prometheus all read it from here.
#
# The key file holds one key; comment lines (#) are skipped. Basalt takes a
# single key, so only the first one counts.
{ lib, pkgs, settings, ... }:
let
  keyFile = settings.remote.apiKeyFile;

  # Creates the key file on first boot if it doesn't exist (never in the repo).
  init = pkgs.writeShellScript "llama-api-key-init" ''
    set -eu
    umask 077
    if [ ! -s ${keyFile} ]; then
      mkdir -p "$(dirname ${keyFile})"
      echo "# Basalt's API key. Generated $(date -Is)." > ${keyFile}
      ${pkgs.openssl}/bin/openssl rand -hex 32 >> ${keyFile}
      echo "Generated a new API key in ${keyFile}"
    fi
    # The key alone, without comments, for Prometheus.
    grep -v '^[[:space:]]*#' ${keyFile} | grep -m1 . | tr -d '\n' > ${dirOf keyFile}/first-key
    chmod 600 ${keyFile} ${dirOf keyFile}/first-key
  '';
in
lib.mkIf (keyFile != null) {
  systemd.services.llama-api-key-init = {
    description = "Create the LLM API key if missing";
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = init;
    };
  };
}
