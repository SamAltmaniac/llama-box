# Monitoring: Prometheus + Grafana on the host.
#   - nvidia-gpu exporter (both cards: RTX 5070 + RTX 5060 Ti)
#   - node exporter (CPU, RAM, disk, CPU temperature, service states)
#   - llama-server's and Basalt's own /metrics (tokens/s), scraped with an API
#     key; only one of them runs at a time, so the other target shows as down
# Grafana serves the "llama-box" dashboard on :3000 (LAN) and, via Tailscale,
# on https://<host>.<tailnet>.ts.net:8443 (see modules/remote-access.nix).
{ config, lib, pkgs, settings, ... }:
let
  keyFile = settings.remote.apiKeyFile;
  metricsKeyFile = "${dirOf keyFile}/metrics-key";
  secretsDir = "/var/lib/grafana-secrets";
  basalt = settings.basalt or { enable = false; };

  dashboards = pkgs.writeTextDir "llama-box.json"
    (builtins.toJSON (import ./dashboard.nix { inherit lib; }));

  grafanaSecrets = pkgs.writeShellScript "grafana-secrets-init" ''
    set -eu
    umask 077
    mkdir -p ${secretsDir}
    for f in admin-password secret-key; do
      [ -s ${secretsDir}/$f ] || ${pkgs.openssl}/bin/openssl rand -base64 24 | tr -d '\n' > ${secretsDir}/$f
    done
    chown -R grafana:grafana ${secretsDir}
    chmod 700 ${secretsDir}
    chmod 400 ${secretsDir}/*
  '';
in
{
  # ---------------------------------------------------------------- exporters
  services.prometheus.exporters.nvidia-gpu = {
    enable = true;
    listenAddress = "127.0.0.1";
  };
  services.prometheus.exporters.node = {
    enable = true;
    listenAddress = "127.0.0.1";
    enabledCollectors = [ "systemd" ];
  };

  # --------------------------------------------------------------- prometheus
  services.prometheus = {
    enable = true;
    listenAddress = "127.0.0.1";
    port = 9090;
    retentionTime = "30d";
    globalConfig.scrape_interval = "5s";
    # The llama-server key file only exists at runtime.
    checkConfig = "syntax-only";
    scrapeConfigs = [
      {
        job_name = "gpu";
        static_configs = [{ targets = [ "127.0.0.1:9835" ]; labels.machine = "host"; }];
      }
      {
        job_name = "node";
        static_configs = [{ targets = [ "127.0.0.1:9100" ]; labels.machine = "host"; }];
      }
      ({
        job_name = "llama-server";
        static_configs = [{ targets = [ "127.0.0.1:${toString settings.llm.port}" ]; }];
      } // lib.optionalAttrs (keyFile != null) {
        authorization.credentials_file = "/run/credentials/prometheus.service/llama-metrics-key";
      })
    ] ++ lib.optional basalt.enable ({
      job_name = "basalt";
      params.format = [ "prometheus" ]; # its /metrics is JSON otherwise
      static_configs = [{ targets = [ "127.0.0.1:${toString basalt.port}" ]; }];
    } // lib.optionalAttrs (keyFile != null) {
      authorization.credentials_file = "/run/credentials/prometheus.service/basalt-key";
    });
  };

  # Hand Prometheus the scrape key without making the secrets dir readable.
  systemd.services.prometheus = lib.mkIf (keyFile != null) {
    requires = [ "llama-api-key-init.service" ];
    after = [ "llama-api-key-init.service" ];
    serviceConfig.LoadCredential = [
      "llama-metrics-key:${metricsKeyFile}"
      "basalt-key:${dirOf keyFile}/first-key" # Basalt takes one key only
    ];
  };

  # ------------------------------------------------------------------ grafana
  systemd.services.grafana-secrets-init = {
    description = "Create Grafana admin password and secret key if missing";
    before = [ "grafana.service" ];
    requiredBy = [ "grafana.service" ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = grafanaSecrets;
    };
  };

  services.grafana = {
    enable = true;
    settings = {
      server = {
        http_addr = "0.0.0.0";
        http_port = 3000;
      };
      security = {
        admin_user = "admin";
        admin_password = "$__file{${secretsDir}/admin-password}";
        secret_key = "$__file{${secretsDir}/secret-key}";
        cookie_secure = false; # LAN is plain http; Tailscale adds TLS in front
      };
      users.allow_sign_up = false;
      "auth.anonymous".enabled = false;
      analytics = {
        reporting_enabled = false;
        check_for_updates = false;
      };
      dashboards.default_home_dashboard_path = "${dashboards}/llama-box.json";
    };
    provision = {
      enable = true;
      datasources.settings = {
        apiVersion = 1;
        datasources = [{
          name = "Prometheus";
          type = "prometheus";
          uid = "prometheus";
          url = "http://127.0.0.1:9090";
          isDefault = true;
          jsonData.timeInterval = "5s";
        }];
      };
      dashboards.settings = {
        apiVersion = 1;
        providers = [{
          name = "llama-box";
          options.path = dashboards;
          allowUiUpdates = false;
        }];
      };
    };
  };

  networking.firewall.allowedTCPPorts = [ 3000 ];
}
