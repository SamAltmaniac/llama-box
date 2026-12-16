"""Xmobar weather widget from the Bureau of Meteorology's anonymous FTP feeds.

Prints one line of xmobar markup, e.g.

    󰖕 21° 12/27 󰖗 0.4mm 30%  ⚠ Severe Thunderstorm +1

  icon   today's forecast icon (BOM forecast_icon_code)
  21°    latest observation at the station (Canberra Airport by default)
  12/27  today's forecast min/max (falls back to the observed overnight
         min / daytime max when the afternoon forecast has dropped the min)
  0.4mm  observed rain since 9 am
  30%    forecast chance of rain today
  ⚠ ...  current warnings for the state/territory, first one named, red

Data (all free, anonymous, the same products BOM's own site is built from):
  observations  IDN60920.xml  NSW/ACT state obs, every 10 min
  forecast      IDN11060.xml  NSW/ACT précis (town) forecasts, few times a day
  warnings      IDZ00061.warnings_act.xml  ACT warnings RSS

BOM's JSON app API (api.weather.bom.gov.au) started returning 403 to scripts
in December 2026, so this uses the FTP products, which BOM publishes for
exactly this kind of use, and only falls back to the same files over HTTPS.

Polite polling: xmobar runs this every minute, but each file is only fetched
when its cached copy is older than its interval, and a failed fetch is not
retried for RETRY seconds. Offline, the last good data is shown greyed out
(with "?" once it is more than STALE seconds old) instead of failing.

Usage: xmobar-weather <station wmo id> <forecast aac or name> <obs product>
                      <forecast product> <warnings product>
"""

import os
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime

FTP = "ftp://ftp.bom.gov.au/anon/gen/fwo/"
HTTPS = "https://www.bom.gov.au/fwo/"
UA = "llama-box-xmobar-weather/1.0"
TIMEOUT = 15
RETRY = 300  # seconds to wait after a failed fetch
STALE = 2 * 3600  # older than this: show "?"

RED, LABEL, MIN, MAX, RAIN, DIM = "#ff3e7b", "#91889b", "#40b4c4", "#eb64b9", "#40b4c4", "#91889b"

# BOM forecast_icon_code -> Nerd Font Material Design weather glyph.
ICONS = {
    1: 0xF0599, 2: 0xF0594, 3: 0xF0595, 4: 0xF0590, 6: 0xF0591, 8: 0xF0597,
    9: 0xF059D, 10: 0xF0591, 11: 0xF0597, 12: 0xF0596, 13: 0xF059D,
    14: 0xF0598, 15: 0xF0598, 16: 0xF0593, 17: 0xF0597, 18: 0xF0596,
    19: 0xF059D,
}
RAIN_ICON = 0xF0597


def cache_dir():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    d = os.path.join(base, "xmobar-weather")
    os.makedirs(d, exist_ok=True)
    return d


def age(path):
    try:
        return time.time() - os.path.getmtime(path)
    except OSError:
        return None


def fetch(name, interval):
    """Return (bytes or None, age in seconds) for a BOM product file."""
    d = cache_dir()
    path, tried = os.path.join(d, name), os.path.join(d, name + ".try")
    a = age(path)
    if a is None or a > interval:
        t = age(tried)
        if t is None or t > RETRY:
            open(tried, "w").close()
            for base in (FTP, HTTPS):
                try:
                    req = urllib.request.Request(base + name, headers={"User-Agent": UA})
                    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                        data = r.read()
                    ET.fromstring(data)  # only cache something that parses
                    tmp = path + ".tmp"
                    with open(tmp, "wb") as f:
                        f.write(data)
                    os.replace(tmp, path)
                    a = 0
                    break
                except Exception:
                    continue
    try:
        with open(path, "rb") as f:
            return f.read(), age(path)
    except OSError:
        return None, None


def num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def observation(data, station):
    """{type: text} of the latest period at the station, or {}."""
    if not data:
        return {}
    for st in ET.fromstring(data).iter("station"):
        if st.get("wmo-id") == station or st.get("bom-id") == station:
            return {e.get("type"): (e.text or "").strip() for e in st.iter("element")}
    return {}


def forecast(data, area):
    """{type: text} of today's (or the first) forecast period, or {}."""
    if not data:
        return {}
    for a in ET.fromstring(data).iter("area"):
        if a.get("aac") == area or (a.get("description") or "").lower() == area.lower():
            periods = a.findall("forecast-period")
            today = datetime.now().astimezone().date().isoformat()
            pick = next((p for p in periods if (p.get("start-time-local") or "").startswith(today)),
                        periods[0] if periods else None)
            if pick is None:
                return {}
            return {e.get("type"): (e.text or "").strip() for e in pick}
    return {}


def warnings(data):
    """Titles of current (not cancelled) warnings."""
    if not data:
        return []
    out = []
    for item in ET.fromstring(data).iter("item"):
        t = (item.findtext("title") or "").strip()
        if t and "cancel" not in t.lower():
            out.append(t)
    return out


def short_warning(title):
    # "Severe Thunderstorm Warning for the Australian Capital Territory"
    #   -> "Severe Thunderstorm"
    t = title.split(" for ")[0]
    for w in (" Warning", " warning"):
        t = t.replace(w, "")
    t = t.strip(" -:") or title
    return t if len(t) <= 24 else t[:23] + "…"


def first(*vals):
    return next((v for v in vals if v is not None), None)


def deg(v):
    return "–" if v is None else f"{v:.0f}"


def main():
    station, area, obs_p, fc_p, warn_p = sys.argv[1:6]

    obs_raw, obs_age = fetch(obs_p + ".xml", 600)
    fc_raw, fc_age = fetch(fc_p + ".xml", 3600)
    warn_raw, warn_age = fetch(warn_p + ".xml", 600)

    try:
        obs = observation(obs_raw, station)
    except ET.ParseError:
        obs = {}
    try:
        fc = forecast(fc_raw, area)
    except ET.ParseError:
        fc = {}
    try:
        warns = warnings(warn_raw) if warn_age is not None and warn_age < STALE else []
    except ET.ParseError:
        warns = []

    if not obs and not fc:
        print(f"<fc={DIM}>wx offline</fc>")
        return

    parts = []
    icon = ICONS.get(int(num(fc.get("forecast_icon_code")) or 0))
    if icon:
        parts.append(chr(icon))

    stale = obs_age is None or obs_age > STALE
    temp = num(obs.get("air_temperature"))
    t = f"{deg(temp)}°" + ("?" if stale and temp is not None else "")
    parts.append(f"<fc={DIM}>{t}</fc>" if stale else t)

    # "or" would drop a 0° minimum, a normal Canberra winter morning.
    lo = first(num(fc.get("air_temperature_minimum")), num(obs.get("minimum_air_temperature")))
    hi = first(num(fc.get("air_temperature_maximum")), num(obs.get("maximum_air_temperature")))
    if lo is not None or hi is not None:
        parts.append(f"<fc={MIN}>{deg(lo)}</fc>/<fc={MAX}>{deg(hi)}</fc>")

    rain = num(obs.get("rainfall"))
    chance = fc.get("probability_of_precipitation", "")
    r = " ".join(x for x in ((f"{rain:g}mm" if rain is not None else ""), chance) if x)
    if r:
        parts.append(f"<fc={RAIN}>{chr(RAIN_ICON)}</fc> {r}")

    line = " ".join(parts)
    if warns:
        more = f" +{len(warns) - 1}" if len(warns) > 1 else ""
        line += f"  <fc={RED}>⚠ {short_warning(warns[0])}{more}</fc>"
    print(line)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print(f"<fc={DIM}>wx ?</fc>")
