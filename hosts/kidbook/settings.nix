# kidbook: a child's laptop (2012 Retina MacBook Pro) whose main job is
# reaching the voice tutor on llama over Tailscale. Edit before installing.
# This repo is public: no passwords, keys or tokens here.
{
  hostName = "kidbook";
  timeZone = "Australia/Sydney";

  # Install target: `ls -l /dev/disk/by-id/` on the Mac (WIPES it).
  disk = "/dev/disk/by-id/CHANGE-ME";

  # The child's account: logs in automatically, no password, no sudo.
  kid = {
    name = "kid";
    # Shown nowhere important; the login is automatic.
    description = "Kid";
  };

  # The grown-up's account, for SSH and maintenance (sudo).
  parent = {
    name = "eric";
    sshKeys = [
      # "ssh-ed25519 AAAA... eric@llama"
    ];
    # Used until you run `passwd`. Change it.
    initialPassword = "changeme";
  };

  # The tutor (Open WebUI on llama, tailnet-only HTTPS). Replace CHANGE-ME
  # with your tailnet name: `tailscale status --json | jq -r .MagicDNSSuffix`
  # on llama prints e.g. "tail1234.ts.net".
  tutorUrl = "https://llama.CHANGE-ME.ts.net:4443/";

  browser = {
    # true = Firefox opens only the tutor (and allowedSites); everything
    # else shows a "blocked" page. false = normal web.
    lockToTutor = true;
    # Extra sites she may open, as match patterns, e.g. "https://www.abc.net.au/*".
    allowedSites = [ ];
  };

  # Highest volume the dock and volume keys allow (1.0 = 100%).
  # Lower it if she uses headphones.
  maxVolume = 1.0;

  # Screen time (modules/screen-time, docs/kidbook.md "Screen time").
  # Changes here need a rebuild. For today only, use the 🔑 pad on her
  # screen or `sudo screen-time add 15` / `pause` / `stop` (also over SSH).
  screenTime = {
    enable = true;
    # Minutes of screen a day. Weekend = the days in weekendDays.
    minutes = { weekday = 60; weekend = 90; };
    weekendDays = [ "Sat" "Sun" ];
    # No screen before this time ("HH:MM", 24-hour), or null for none.
    morning = "07:00";
    # Screens off for the night, or null for none. An hour before bed is
    # the usual advice.
    screensOff = { weekday = "18:30"; weekend = "19:00"; };
    # Minutes before screens-off when the screen turns warmer (less blue)
    # and the countdown shows a moon. 0 = no wind-down.
    windDown = 20;
    # Reminders (minutes left): a card under the top bar, a chime and the
    # tutor's voice ("Five more minutes...").
    warnings = [ 10 5 1 ];
    # A wiggle break after every `every` minutes of use, `length` minutes
    # long (not counted). A rest of `length` minutes away counts as one.
    # every = 0: no breaks.
    breaks = { every = 30; length = 5; };
    # Minutes without touching anything before time stops counting.
    idleMinutes = 10;
    # Minutes on the "all done" / "goodnight" page before the laptop
    # sleeps. 0 = never.
    sleepAfter = 10;
  };

  # Drawing tablet (Wacom Intuos or other Wacom) for the ✏️ Sketch app.
  tablet = {
    # Intuos "Pen & Touch" models also work as a big trackpad. Off by
    # default so her hand doesn't move the pointer while she draws.
    touch = false;
  };

  # Wi-Fi driver for the BCM4331:
  #   "b43" - open kernel driver + Broadcom firmware (default)
  #   "wl"  - Broadcom's closed driver (broadcom-sta). Use only if b43 is
  #           unreliable: nixpkgs flags it insecure (CVE-2019-9501/9502,
  #           remote code execution over Wi-Fi).
  wifiDriver = "b43";
}
