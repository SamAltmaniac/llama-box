# Grafana dashboard for llama-box, generated as JSON.
# Every GPU series is joined to nvidia_smi_gpu_info so it carries a readable
# label: "<model> (<bus>)", e.g. "RTX 5060 Ti (0B:00.0)".
{ lib }:
let
  ds = { type = "prometheus"; uid = "prometheus"; };

  # Attach model + PCI bus labels to a per-GPU metric and shorten them.
  gpu = m: ''
    label_replace(
      label_replace(
        ${m} * on(uuid) group_left(name, pci_bus_id) nvidia_smi_gpu_info,
        "gpu", "$1", "name", "(?:NVIDIA )?(?:GeForce )?(.*)"),
      "bus", "$1", "pci_bus_id", "[0-9A-Fa-f]+:(.*)")'';
  gpuLegend = "{{gpu}} ({{bus}})";

  target = expr: legend: {
    datasource = ds;
    expr = expr;
    legendFormat = legend;
    refId = "A";
  };

  thresholds = steps: {
    mode = "absolute";
    steps = map (s: { color = s.c; value = s.v; }) steps;
  };

  tempThresholds = thresholds [
    { c = "green"; v = null; }
    { c = "yellow"; v = 75; }
    { c = "red"; v = 83; }
  ];

  # Panel builders ------------------------------------------------------------
  timeseries = { title, expr, legend ? gpuLegend, unit, x, y, w ? 12, h ? 8, min ? null, max ? null, th ? null }: {
    type = "timeseries";
    inherit title;
    datasource = ds;
    gridPos = { inherit x y w h; };
    targets = [ (target expr legend) ];
    fieldConfig = {
      defaults = {
        inherit unit;
        custom = { lineWidth = 2; fillOpacity = 10; showPoints = "never"; };
      }
      // lib.optionalAttrs (min != null) { inherit min; }
      // lib.optionalAttrs (max != null) { inherit max; }
      // lib.optionalAttrs (th != null) {
        thresholds = th;
        custom = { lineWidth = 2; fillOpacity = 10; showPoints = "never"; thresholdsStyle.mode = "dashed"; };
      };
      overrides = [ ];
    };
    options = {
      legend = { displayMode = "table"; placement = "right"; calcs = [ "lastNotNull" "max" ]; };
      tooltip = { mode = "multi"; sort = "desc"; };
    };
  };

  bargauge = { title, expr, legend ? gpuLegend, unit, x, y, w ? 8, h ? 8, min ? 0, max ? null, th }: {
    type = "bargauge";
    inherit title;
    datasource = ds;
    gridPos = { inherit x y w h; };
    targets = [ (target expr legend // { instant = true; }) ];
    fieldConfig.defaults = { inherit unit min; thresholds = th; color.mode = "thresholds"; }
      // lib.optionalAttrs (max != null) { inherit max; };
    options = {
      orientation = "horizontal";
      displayMode = "gradient";
      showUnfilled = true;
      reduceOptions = { calcs = [ "lastNotNull" ]; fields = ""; values = false; };
    };
  };

  stat = { title, expr, legend ? "", unit, x, y, w ? 4, h ? 4, th, decimals ? null }: {
    type = "stat";
    inherit title;
    datasource = ds;
    gridPos = { inherit x y w h; };
    targets = [ (target expr legend // { instant = true; }) ];
    fieldConfig.defaults = { inherit unit; thresholds = th; color.mode = "thresholds"; }
      // lib.optionalAttrs (decimals != null) { inherit decimals; };
    options = {
      colorMode = "background";
      graphMode = "none";
      textMode = "value_and_name";
      reduceOptions = { calcs = [ "lastNotNull" ]; fields = ""; values = false; };
    };
  };

  row = title: y: { type = "row"; inherit title; collapsed = false; gridPos = { x = 0; inherit y; w = 24; h = 1; }; panels = [ ]; };

  green = thresholds [ { c = "green"; v = null; } ];
  upDown = thresholds [ { c = "red"; v = null; } { c = "green"; v = 1; } ];

  # Rows --------------------------------------------------------------------
  panels = [
    (row "GPUs: now" 0)
    (bargauge { title = "Temperature"; expr = gpu "nvidia_smi_temperature_gpu"; unit = "celsius"; max = 95; th = tempThresholds; x = 0; y = 1; })
    (bargauge { title = "Power draw"; expr = gpu "nvidia_smi_power_draw_watts"; unit = "watt"; max = 260;
      th = thresholds [ { c = "green"; v = null; } { c = "yellow"; v = 150; } { c = "red"; v = 220; } ]; x = 8; y = 1; })
    (bargauge { title = "VRAM used"; expr = gpu "(nvidia_smi_memory_used_bytes / nvidia_smi_memory_total_bytes)"; unit = "percentunit"; max = 1;
      th = thresholds [ { c = "green"; v = null; } { c = "yellow"; v = 0.85; } { c = "red"; v = 0.95; } ]; x = 16; y = 1; })

    (stat { title = "Total GPU power"; expr = "sum(nvidia_smi_power_draw_watts)"; unit = "watt"; th = green; x = 0; y = 9; w = 8; })
    (stat { title = "Hottest GPU"; expr = "max(nvidia_smi_temperature_gpu)"; unit = "celsius"; th = tempThresholds; x = 8; y = 9; w = 8; })
    (stat { title = "LLM engine (Basalt or llama-server)"; expr = ''max(node_systemd_unit_state{name=~"(llama-server|basalt).service",state="active"})'';
      unit = "bool_on_off"; th = upDown; x = 16; y = 9; w = 8; })

    (row "GPUs: history" 13)
    (timeseries { title = "Temperature"; expr = gpu "nvidia_smi_temperature_gpu"; unit = "celsius"; th = tempThresholds; x = 0; y = 14; })
    (timeseries { title = "Power draw"; expr = gpu "nvidia_smi_power_draw_watts"; unit = "watt"; min = 0; x = 12; y = 14; })
    (timeseries { title = "GPU utilisation"; expr = gpu "nvidia_smi_utilization_gpu_ratio"; unit = "percentunit"; min = 0; max = 1; x = 0; y = 22; })
    (timeseries { title = "VRAM used"; expr = gpu "nvidia_smi_memory_used_bytes"; unit = "bytes"; min = 0; x = 12; y = 22; })
    (timeseries { title = "Fan speed"; expr = gpu "nvidia_smi_fan_speed_ratio"; unit = "percentunit"; min = 0; max = 1; x = 0; y = 30; })
    (timeseries { title = "Core clock"; expr = gpu "nvidia_smi_clocks_current_graphics_clock_hz"; unit = "hertz"; min = 0; x = 12; y = 30; })
    (timeseries { title = "Power limit (enforced)"; expr = gpu "nvidia_smi_enforced_power_limit_watts"; unit = "watt"; min = 0; x = 0; y = 38; })
    (timeseries { title = "Performance state (P0 = max)"; expr = gpu "nvidia_smi_pstate"; unit = "none"; min = 0; x = 12; y = 38; })

    (row "LLM" 46)
    (timeseries { title = "Generation speed"; legend = "{{job}} {{model_name}}";
      expr = "rate(llamacpp:tokens_predicted_total[1m]) / rate(llamacpp:tokens_predicted_seconds_total[1m]) or rate(basalt_generation_tokens_total[1m]) / rate(basalt_decode_seconds_total[1m])";
      unit = "none"; min = 0; x = 0; y = 47; w = 8; })
    (timeseries { title = "Prompt processing speed"; legend = "{{job}} {{model_name}}";
      expr = "rate(llamacpp:prompt_tokens_total[1m]) / rate(llamacpp:prompt_seconds_total[1m]) or rate(basalt_prompt_tokens_total[1m]) / rate(basalt_prompt_seconds_total[1m])";
      unit = "none"; min = 0; x = 8; y = 47; w = 8; })
    (timeseries { title = "Requests"; legend = "{{__name__}} {{model_name}}";
      expr = "{__name__=~\"llamacpp:requests_(processing|deferred)|basalt_requests_(running|waiting)\"}";
      unit = "none"; min = 0; x = 16; y = 47; w = 8; })

    (row "Host" 55)
    (timeseries { title = "CPU"; legend = "busy";
      expr = ''1 - avg(rate(node_cpu_seconds_total{mode="idle"}[1m]))''; unit = "percentunit"; min = 0; max = 1; x = 0; y = 56; w = 6; })
    (timeseries { title = "CPU temperature"; legend = "{{sensor}}";
      expr = ''node_hwmon_temp_celsius * on(chip) group_left(chip_name) node_hwmon_chip_names{chip_name=~"k10temp|coretemp|zenpower"}'';
      unit = "celsius"; th = tempThresholds; x = 6; y = 56; w = 6; })
    (timeseries { title = "Memory used (excl. page cache)"; legend = "used";
      expr = "node_memory_MemTotal_bytes - node_memory_MemAvailable_bytes";
      unit = "bytes"; min = 0; x = 12; y = 56; w = 6; })
    (timeseries { title = "Root disk used"; legend = "/";
      expr = ''1 - node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"}'';
      unit = "percentunit"; min = 0; max = 1; x = 18; y = 56; w = 6; })
  ];
in
{
  title = "llama-box";
  uid = "llama-box";
  tags = [ "llama-box" "gpu" ];
  timezone = "browser";
  refresh = "10s";
  time = { from = "now-3h"; to = "now"; };
  schemaVersion = 39;
  editable = true;
  inherit panels;
}
