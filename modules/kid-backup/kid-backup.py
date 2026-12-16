#!/usr/bin/env python3
"""kid-backup: versioned backups of the child's work, and getting it back.

One script for both machines (modules/kid-backup, README "Backups"):

  llama    ("server" role) runs a restic REST server on its OS disk, backs
           its own state up into it, keeps the history tidy (forget/prune),
           copies everything to the second copies (cloud, USB disk) and
           restores the latest backups once a week to prove they work.
  kidbook  ("laptop" role) pushes her home folder to llama every hour,
           whenever llama is reachable over Tailscale.

Restic does the real work; this script decides what to back up, keeps the
secrets out of the repo and out of argv, and makes restores hard to get
wrong. Settings come from /etc/kid-backup/config.json (written by Nix).
Run `kid-backup help` for the commands.
"""

import argparse
import datetime as dt
import grp
import json
import os
import pwd
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

CONFIG = Path(os.environ.get("KID_BACKUP_CONFIG", "/etc/kid-backup/config.json"))

# restic exit codes
RC_OK = 0
RC_INCOMPLETE = 3   # snapshot made, but some files could not be read
RC_NO_REPO = 10     # repository does not exist (yet)


class Fail(Exception):
    """A problem to report to the person, without a traceback."""


def load_config():
    try:
        cfg = json.loads(CONFIG.read_text())
    except FileNotFoundError:
        raise Fail(f"{CONFIG} is missing: is services.kid-backup enabled on this machine?")
    state = Path(cfg["stateDir"])
    cfg["_state"] = state
    cfg["_secrets"] = state / "secrets"
    cfg["_status"] = state / "status"
    return cfg


def now():
    return dt.datetime.now(dt.timezone.utc)


def parse_time(s):
    # restic writes RFC 3339 with nanoseconds: trim to microseconds.
    s = s.replace("Z", "+00:00")
    if "." in s:
        head, rest = s.split(".", 1)
        frac = ""
        i = 0
        while i < len(rest) and rest[i].isdigit():
            frac += rest[i]
            i += 1
        s = head + "." + (frac[:6] or "0") + rest[i:]
    return dt.datetime.fromisoformat(s)


def ago(t):
    if t is None:
        return "never"
    secs = (now() - t).total_seconds()
    if secs < 90:
        return "just now"
    if secs < 5400:
        return f"{int(secs // 60)} minutes ago"
    if secs < 36 * 3600:
        return f"{secs / 3600:.0f} hours ago"
    return f"{secs / 86400:.0f} days ago"


def local(t):
    return t.astimezone().strftime("%a %d %b %Y, %H:%M")


def human_size(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000


def say(msg=""):
    print(msg, flush=True)


# ------------------------------------------------------------------ status

def write_status(cfg, name, data):
    d = cfg["_status"]
    d.mkdir(parents=True, exist_ok=True)
    data = dict(data, updated=now().isoformat())
    tmp = d / f".{name}.json.tmp"
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    os.chmod(tmp, 0o644)
    tmp.replace(d / f"{name}.json")


def read_status(cfg, name):
    try:
        return json.loads((cfg["_status"] / f"{name}.json").read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


# ---------------------------------------------------------------- secrets

def read_env_file(path):
    env = {}
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        env[k.strip().removeprefix("export ").strip()] = v
    return env


def random_secret():
    return os.urandom(24).hex()


def write_secret(path, value, mode=0o600, group=None):
    path = Path(path)
    tmp = path.with_name("." + path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(value)
    if group is not None:
        os.chown(tmp, os.geteuid(), grp.getgrnam(group).gr_gid)
    os.chmod(tmp, mode)
    tmp.replace(path)


# ------------------------------------------------------------- repositories

class Repo:
    """How to reach one restic repository, without secrets in argv."""

    def __init__(self, label, env, location):
        self.label = label          # for messages
        self.env = env              # RESTIC_* variables
        self.location = location    # printable, no secrets

    def run(self, cfg, args, capture=False, check=True, quiet=False):
        env = dict(os.environ)
        for k in list(env):
            if k.startswith(("RESTIC_", "AWS_", "B2_", "AZURE_", "GOOGLE_", "RCLONE_")):
                del env[k]
        env.update(self.env)
        env.setdefault("RESTIC_CACHE_DIR", cache_dir(cfg))
        cmd = [cfg["restic"]] + args
        if quiet:
            cmd.insert(1, "--quiet")
        p = subprocess.run(cmd, env=env, text=True,
                           stdout=subprocess.PIPE if capture else None,
                           stderr=subprocess.PIPE if capture else None)
        if check and p.returncode not in (RC_OK,):
            err = (p.stderr or "").strip() if capture else ""
            raise Fail(f"restic {args[0]} on {self.label} failed (exit {p.returncode})"
                       + (f":\n{err}" if err else ""))
        return p

    def json(self, cfg, args):
        p = self.run(cfg, args + ["--json"], capture=True)
        out = p.stdout.strip()
        return json.loads(out) if out else None

    def exists(self, cfg):
        p = self.run(cfg, ["cat", "config", "--no-lock"], capture=True, check=False)
        if p.returncode == RC_OK:
            return True
        if p.returncode == RC_NO_REPO:
            return False
        raise Fail(f"can't open the backups of {self.label} at {self.location} "
                   f"(exit {p.returncode}):\n{p.stderr.strip()}")

    def snapshots(self, cfg, host=None, latest=False):
        args = ["snapshots", "--no-lock"]
        if host:
            args += ["--host", host]
        if latest:
            args += ["--latest", "1"]
        snaps = self.json(cfg, args) or []
        return sorted(snaps, key=lambda s: s["time"])


def cache_dir(cfg):
    who = "root" if os.geteuid() == 0 else pwd.getpwuid(os.geteuid()).pw_name
    return os.path.join(cfg["cacheDir"], who)


def client_repo(cfg, client):
    """A client's repository through the REST server (any role)."""
    if cfg["role"] == "laptop":
        if client != cfg["host"]:
            raise Fail(f"this laptop can only reach its own backups ({cfg['host']}); "
                       f"look at {client}'s on {cfg['serverName']}.")
        envf = cfg["_state"] / "server.env"
        if not envf.exists():
            raise Fail(f"this laptop hasn't joined {cfg['serverName']}'s backups yet. On it, run:\n"
                       f"  ssh {cfg['parent']}@{cfg['serverName']} cat {cfg['joinDir']}/{cfg['host']}.env "
                       f"| sudo kid-backup join")
        e = read_env_file(envf)
        env = {
            "RESTIC_REPOSITORY": f"rest:{cfg['url']}/{client}/",
            "RESTIC_REST_USERNAME": e["RESTIC_REST_USERNAME"],
            "RESTIC_REST_PASSWORD": e["RESTIC_REST_PASSWORD"],
            "RESTIC_PASSWORD": e["RESTIC_PASSWORD"],
        }
    else:
        if client not in cfg["clients"]:
            raise Fail(f"unknown machine {client!r}; known: {', '.join(cfg['clients'])}")
        s = cfg["_secrets"]
        env = {
            "RESTIC_REPOSITORY": f"rest:{cfg['url']}/{client}/",
            "RESTIC_REST_USERNAME": client,
            "RESTIC_REST_PASSWORD": (s / f"{client}.http-password").read_text().strip(),
            "RESTIC_PASSWORD_FILE": str(s / f"{client}.repo-password"),
        }
    return Repo(client, env, f"{cfg['url']}/{client}/")


def local_repo(cfg, client):
    """A client's repository as files on llama (maintenance, as user restic)."""
    path = Path(cfg["serverDir"]) / client
    return Repo(client, {
        "RESTIC_REPOSITORY": str(path),
        "RESTIC_PASSWORD_FILE": str(cfg["_secrets"] / f"{client}.repo-password"),
    }, str(path))


def copy_repo(cfg, copy, client, base=None):
    base = base or copy["repository"]
    env = {
        "RESTIC_REPOSITORY": f"{base.rstrip('/')}/{client}",
        "RESTIC_PASSWORD_FILE": str(cfg["_secrets"] / "copies.repo-password"),
    }
    if copy.get("environmentFile"):
        env.update(read_env_file(copy["environmentFile"]))
    return Repo(f"{client} ({copy['name']} copy)", env, f"{base.rstrip('/')}/{client}")


def server_up(cfg, wait=0):
    """True once the REST server answers (any HTTP status counts)."""
    deadline = time.monotonic() + wait
    while True:
        try:
            urllib.request.urlopen(cfg["url"] + "/", timeout=5)
            return True
        except urllib.error.HTTPError:
            return True
        except (urllib.error.URLError, OSError):
            if time.monotonic() >= deadline:
                return False
            time.sleep(10)


# ------------------------------------------------------------------ backup

def real(p):
    """Resolve symlinks (DynamicUser state lives in /var/lib/private)."""
    return os.path.realpath(p)


GLOB = set("*?[")


def real_pattern(pat):
    """Resolve symlinks in the plain (glob-free) leading part of an absolute
    exclude pattern, since backups use real paths."""
    if not pat.startswith("/"):
        return pat
    parts = pat.split("/")
    i = 1
    while i < len(parts) and not (GLOB & set(parts[i])):
        i += 1
    head = real("/".join(parts[:i]) or "/")
    return "/".join([head.rstrip("/")] + parts[i:]) if i < len(parts) else head


def stage_sqlite(cfg):
    """Consistent copies of live SQLite databases, made with SQLite's own
    online backup, under staging/ mirroring their real path. Returns
    (staged paths, exclude patterns for the live files)."""
    staging = cfg["_state"] / "staging"
    if staging.exists():
        shutil.rmtree(staging)
    staged, excludes = [], []
    for db in cfg.get("sqlite", []):
        src = real(db)
        if not os.path.exists(src):
            continue
        dst = staging / src.lstrip("/")
        dst.parent.mkdir(parents=True, exist_ok=True)
        s = sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=60)
        d = sqlite3.connect(dst)
        with d:
            s.backup(d)
        ok = d.execute("PRAGMA integrity_check").fetchone()[0]
        s.close()
        d.close()
        if ok != "ok":
            raise Fail(f"{db}: the live database fails its integrity check ({ok}); not backing up a broken copy")
        staged.append(str(dst))
        for suffix in ("", "-wal", "-shm", "-journal"):
            excludes.append(src + suffix)
    if staged:
        staged.insert(0, str(staging))
    return staged, excludes


def cmd_run(cfg, args):
    """Back this machine up now (the hourly timer runs this)."""
    host = cfg["host"]
    started = now()
    status = {"host": host, "started": started.isoformat()}

    if cfg["role"] == "laptop" and not (cfg["_state"] / "server.env").exists():
        status.update(ok=False, result="not joined", message="run `kid-backup join` once (README, Backups)")
        write_status(cfg, "backup", status)
        say("Not joined to llama's backups yet: nothing to do.")
        return 0

    if not server_up(cfg, wait=args.wait):
        prev = read_status(cfg, "backup") or {}
        status.update(prev, ok=prev.get("ok", False), result="server unreachable",
                      lastAttempt=started.isoformat())
        write_status(cfg, "backup", status)
        say(f"{cfg['serverName']} isn't reachable ({cfg['url']}); will try again next hour.")
        return 0  # not a failure: the laptop is often away from home

    repo = client_repo(cfg, host)
    if not repo.exists(cfg):
        say(f"Creating the backup repository for {host}...")
        repo.run(cfg, ["init"])

    paths = []
    missing = []
    for p in cfg["paths"]:
        r = real(p)
        (paths if os.path.exists(r) else missing).append(r)
    staged, live_db_excludes = stage_sqlite(cfg)
    paths += staged
    if not paths:
        raise Fail("none of the paths to back up exist yet")

    with tempfile.TemporaryDirectory(prefix="kid-backup-") as tmp:
        files_from = Path(tmp) / "paths"
        files_from.write_text("\n".join(paths) + "\n")
        excl = Path(tmp) / "exclude"
        excl.write_text("\n".join([real_pattern(x) for x in cfg["exclude"]] + live_db_excludes) + "\n")
        bargs = ["backup", "--host", host, "--tag", args.tag,
                 "--files-from-verbatim", str(files_from),
                 "--exclude-file", str(excl), "--exclude-caches",
                 "--retry-lock", "15m", "--json"]
        p = repo.run(cfg, bargs, capture=True, check=False)

    summary = None
    for line in (p.stdout or "").splitlines():
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if msg.get("message_type") == "summary":
            summary = msg
    if p.returncode not in (RC_OK, RC_INCOMPLETE) or summary is None:
        status.update(ok=False, result="failed", message=(p.stderr or "").strip()[-2000:],
                      lastAttempt=started.isoformat())
        write_status(cfg, "backup", status)
        raise Fail(f"backup failed (restic exit {p.returncode}):\n{(p.stderr or '').strip()}")

    status.update(
        ok=True,
        result="incomplete" if p.returncode == RC_INCOMPLETE else "ok",
        lastSuccess=now().isoformat(), lastAttempt=started.isoformat(),
        snapshot=summary.get("snapshot_id"),
        files=summary.get("total_files_processed"),
        bytes=summary.get("total_bytes_processed"),
        added=summary.get("data_added"),
        missingPaths=missing,
        warnings=(p.stderr or "").strip()[-2000:] if p.returncode == RC_INCOMPLETE else "",
    )
    write_status(cfg, "backup", status)
    say(f"Backed up {host}: {summary.get('total_files_processed')} files, "
        f"{human_size(summary.get('data_added', 0))} new, snapshot {str(summary.get('snapshot_id'))[:8]}.")
    if missing:
        say("Not there yet (skipped): " + ", ".join(missing))
    if p.returncode == RC_INCOMPLETE:
        say("Some files couldn't be read:\n" + (p.stderr or "").strip())
    return 0


# ------------------------------------------------------------ maintenance

def forget_args(cfg):
    k = cfg["keep"]
    return ["forget", "--prune", "--group-by", "host",
            "--keep-hourly", str(k["hourly"]), "--keep-daily", str(k["daily"]),
            "--keep-weekly", str(k["weekly"]), "--keep-monthly", str(k["monthly"]),
            "--keep-yearly", str(k["yearly"]), "--keep-tag", "keep",
            "--max-unused", "5%"]


def cmd_maintain(cfg, args):
    """Thin out old snapshots and check every repository (daily, user restic)."""
    results = {}
    for client in cfg["clients"]:
        repo = local_repo(cfg, client)
        if not (Path(repo.location) / "config").exists():
            results[client] = {"ok": True, "result": "no backups yet"}
            continue
        try:
            repo.run(cfg, ["unlock"], quiet=True)
            repo.run(cfg, forget_args(cfg) + ["--retry-lock", "30m"], quiet=True)
            repo.run(cfg, ["check", "--retry-lock", "30m"], quiet=True)
            results[client] = {"ok": True, "result": "ok", "at": now().isoformat()}
            say(f"{client}: tidied and checked.")
        except Fail as e:
            results[client] = {"ok": False, "result": str(e)[-2000:], "at": now().isoformat()}
            say(f"{client}: {e}")
    write_status(cfg, "maintain", {"repos": results})
    write_metrics(cfg)
    return 0 if all(r["ok"] for r in results.values()) else 1


# ------------------------------------------------------------------ copies

def usb_mount(cfg, copy):
    dev = Path("/dev/disk/by-label") / copy["usbLabel"]
    if not dev.exists():
        return None
    mnt = Path("/run/kid-backup/usb") / copy["name"]
    mnt.mkdir(parents=True, exist_ok=True)
    if not os.path.ismount(mnt):
        subprocess.run(["mount", "-o", "noatime", str(dev), str(mnt)], check=True)
    (mnt / "kid-backup").mkdir(exist_ok=True)
    return mnt


def usb_unmount(mnt):
    subprocess.run(["sync"])
    subprocess.run(["umount", str(mnt)])


def not_set_up(copy):
    """Why a cloud copy can't run yet (settings placeholder, no keys file)."""
    if copy.get("usbLabel"):
        return None
    if "CHANGE-ME" in copy["repository"]:
        return "not set up yet: put your bucket name in settings.nix (backup.copies)"
    if copy.get("environmentFile") and not os.path.exists(copy["environmentFile"]):
        return f"not set up yet: its keys file {copy['environmentFile']} is missing"
    return None


def copy_one(cfg, copy, base=None):
    """Bring one second copy up to date for every client."""
    secrets = cfg["_secrets"]
    out = {}
    for client in cfg["clients"]:
        src = client_repo(cfg, client)
        if not src.exists(cfg):
            out[client] = {"ok": True, "result": "no backups yet"}
            continue
        dst = copy_repo(cfg, copy, client, base)
        with tempfile.TemporaryDirectory(prefix="kid-backup-") as tmp:
            # The source's REST address with its login, in a 0600 file, so the
            # password never shows in `ps`.
            fr = Path(tmp) / "from"
            user = src.env["RESTIC_REST_USERNAME"]
            pw = src.env["RESTIC_REST_PASSWORD"]
            host_port = cfg["url"].split("://", 1)[1]
            fr.write_text(f"rest:http://{user}:{pw}@{host_port}/{client}/\n")
            os.chmod(fr, 0o600)
            from_args = ["--from-repository-file", str(fr),
                         "--from-password-file", str(secrets / f"{client}.repo-password")]
            try:
                if not dst.exists(cfg):
                    say(f"{copy['name']}: creating {dst.location}")
                    dst.run(cfg, ["init", "--copy-chunker-params"] + from_args, quiet=True)
                dst.run(cfg, ["copy", "--retry-lock", "15m"] + from_args, quiet=True)
                dst.run(cfg, ["unlock"], quiet=True)
                dst.run(cfg, forget_args(cfg), quiet=True)
                dst.run(cfg, ["check"], quiet=True)
                latest = dst.snapshots(cfg, host=client, latest=True)
                out[client] = {"ok": True, "result": "ok",
                               "latest": latest[-1]["time"] if latest else None}
                say(f"{copy['name']}: {client} copied and checked.")
            except Fail as e:
                out[client] = {"ok": False, "result": str(e)[-2000:]}
                say(f"{copy['name']}: {client}: {e}")
    return out


def cmd_copy(cfg, args):
    """Update the second copies (cloud, USB disk)."""
    copies = [c for c in cfg["copies"] if not args.name or c["name"] == args.name]
    if args.name and not copies:
        raise Fail(f"no copy named {args.name!r} in settings")
    if not copies:
        say("No second copies are set up (settings.nix, backup.copies).")
        return 0
    rc = 0
    for copy in copies:
        prev = read_status(cfg, f"copy-{copy['name']}") or {}
        why = not_set_up(copy)
        if why:
            say(f"{copy['name']}: {why}")
            write_status(cfg, f"copy-{copy['name']}", dict(prev, name=copy["name"], ok=False,
                                                            result=why, lastAttempt=now().isoformat()))
            continue
        mnt = None
        base = None
        if copy.get("usbLabel"):
            mnt = usb_mount(cfg, copy)
            if mnt is None:
                say(f"{copy['name']}: the USB disk labelled {copy['usbLabel']} isn't plugged in; skipped.")
                continue
            base = str(mnt / "kid-backup")
        try:
            res = copy_one(cfg, copy, base)
        finally:
            if mnt is not None:
                usb_unmount(mnt)
        ok = all(r["ok"] for r in res.values())
        st = {"name": copy["name"], "ok": ok, "repos": res, "lastAttempt": now().isoformat()}
        st["lastSuccess"] = now().isoformat() if ok else prev.get("lastSuccess")
        write_status(cfg, f"copy-{copy['name']}", st)
        if mnt is not None and ok:
            say(f"{copy['name']}: done. You can unplug the USB disk now.")
        rc |= 0 if ok else 1
    write_metrics(cfg)
    return rc


# ------------------------------------------------------------------- drill

PNG = b"\x89PNG\r\n\x1a\n"
JPEG = b"\xff\xd8\xff"


def verify_tree(root):
    """Open what was restored the way the apps would.

    Returns (counts, problems, notes). A database that fails SQLite's own
    integrity check is a problem: every database is checked before it's
    backed up, so a bad one here means the backup is damaged. A picture or
    diary page that won't parse is only a note: it may have been saved like
    that (the bytes themselves are verified by restic's --verify)."""
    problems, notes = [], []
    counts = {"files": 0, "sqlite": 0, "json": 0, "images": 0}
    for dirpath, _, files in os.walk(root):
        for f in files:
            p = os.path.join(dirpath, f)
            counts["files"] += 1
            if os.path.islink(p):
                continue
            low = f.lower()
            if low.endswith((".db", ".sqlite", ".sqlite3")):
                try:
                    c = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
                    r = c.execute("PRAGMA integrity_check").fetchone()[0]
                    n = c.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]
                    c.close()
                    counts["sqlite"] += 1
                    if r != "ok" or n == 0:
                        problems.append(f"{p}: database check says {r!r}, {n} tables")
                except sqlite3.Error as e:
                    problems.append(f"{p}: {e}")
                continue
            try:
                if low.endswith(".json"):
                    json.loads(Path(p).read_bytes() or b"null")
                    counts["json"] += 1
                elif low.endswith(".png"):
                    counts["images"] += 1
                    with open(p, "rb") as fh:
                        if fh.read(8) != PNG:
                            notes.append(f"{p}: not a readable PNG")
                elif low.endswith((".jpg", ".jpeg")):
                    counts["images"] += 1
                    with open(p, "rb") as fh:
                        if fh.read(3) != JPEG:
                            notes.append(f"{p}: not a readable JPEG")
            except (ValueError, OSError) as e:
                notes.append(f"{p}: {e}")
    return counts, problems, notes


def drill_repo(cfg, repo, client, scratch):
    snaps = repo.snapshots(cfg, host=client, latest=True)
    if not snaps:
        return {"ok": True, "result": "no backups yet"}
    snap = snaps[-1]
    target = scratch / client
    # --verify reads every restored file back and checks it against the
    # backup's own checksums.
    repo.run(cfg, ["restore", snap["id"], "--target", str(target), "--no-lock", "--verify"], quiet=True)
    counts, problems, notes = verify_tree(target)
    expected = (snap.get("summary") or {}).get("total_files_processed")
    if expected is not None and counts["files"] < expected:
        problems.append(f"restored {counts['files']} files, the backup lists {expected}")
    shutil.rmtree(target, ignore_errors=True)
    return {"ok": not problems, "snapshot": snap["short_id"], "snapshotTime": snap["time"],
            "counts": counts, "problems": problems[:50], "notes": notes[:50],
            "result": "ok" if not problems else f"{len(problems)} problems"}


def cmd_drill(cfg, args):
    """Restore the latest backups into a scratch folder and open every file
    the way the apps would (weekly). Proves a restore works before it's needed."""
    scratch = cfg["_state"] / "drill"
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(mode=0o700, parents=True)
    out = {}
    try:
        for client in cfg["clients"] if cfg["role"] == "server" else [cfg["host"]]:
            repo = client_repo(cfg, client)
            try:
                if not repo.exists(cfg):
                    out[client] = {"ok": True, "result": "no backups yet"}
                    continue
                out[client] = drill_repo(cfg, repo, client, scratch)
                # Read back a slice of the stored data too, not just the index.
                repo.run(cfg, ["check", "--read-data-subset", cfg["drillReadData"]], quiet=True)
            except Fail as e:
                out[client] = {"ok": False, "result": str(e)[-2000:]}
            say(f"{client}: {out[client]['result']}")
        if cfg["role"] == "server" and not args.local_only:
            for copy in cfg["copies"]:
                if copy.get("usbLabel") or not_set_up(copy):
                    continue  # USB: checked every time it's plugged in
                for client in cfg["clients"]:
                    key = f"{client}@{copy['name']}"
                    try:
                        repo = copy_repo(cfg, copy, client)
                        if not repo.exists(cfg):
                            out[key] = {"ok": True, "result": "no copy yet"}
                        else:
                            out[key] = drill_repo(cfg, repo, client, scratch)
                    except Fail as e:
                        out[key] = {"ok": False, "result": str(e)[-2000:]}
                    say(f"{key}: {out[key]['result']}")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    ok = all(r["ok"] for r in out.values())
    write_status(cfg, "drill", {"ok": ok, "repos": out})
    write_metrics(cfg)
    return 0 if ok else 1


# ----------------------------------------------------------------- restore

def resolve_what(cfg, what):
    """A name from settings (drawings, diary, ...) or a path -> real paths."""
    named = cfg.get("named", {})
    if what in named:
        return [real(p) for p in named[what]]
    if not what.startswith("/"):
        raise Fail(f"{what!r}: give an absolute path or one of: {', '.join(sorted(named)) or '(none)'}")
    return [real(what)]


def pick_snapshot(cfg, repo, client, snapshot=None, date=None):
    snaps = repo.snapshots(cfg, host=client)
    if not snaps:
        raise Fail(f"there are no backups of {client} yet")
    if snapshot:
        for s in snaps:
            if s["id"].startswith(snapshot) or s["short_id"] == snapshot:
                return s
        raise Fail(f"no backup {snapshot} of {client}; see `kid-backup list {client}`")
    if date:
        try:
            if "T" in date or " " in date:
                end = dt.datetime.fromisoformat(date.replace(" ", "T"))
            else:
                end = dt.datetime.fromisoformat(date) + dt.timedelta(days=1) - dt.timedelta(seconds=1)
        except ValueError:
            raise Fail(f"{date!r}: use YYYY-MM-DD or YYYY-MM-DDTHH:MM")
        if end.tzinfo is None:
            end = end.astimezone()
        before = [s for s in snaps if parse_time(s["time"]) <= end]
        if not before:
            raise Fail(f"no backup of {client} from {date} or earlier; the first is {local(parse_time(snaps[0]['time']))}")
        return before[-1]
    return snaps[-1]


def includes_for(cfg, snap, paths):
    """restic --include patterns for the paths, adding the staged copy of any
    SQLite database inside them."""
    staging = str(cfg["_state"] / "staging")
    inc = []
    for p in paths:
        inc.append(p)
        for db in cfg.get("sqlite", []):
            r = real(db)
            if r == p or r.startswith(p.rstrip("/") + "/") or p.startswith(r):
                inc.append(staging + r)
    return inc


def staged_dbs_in(cfg, includes):
    staging = str(cfg["_state"] / "staging")
    out = []
    for db in cfg.get("sqlite", []):
        r = real(db)
        if includes is None or (staging + r) in includes:
            out.append((staging + r, r))
    return out


def systemctl(*a):
    subprocess.run(["systemctl", *a], check=False)


def cmd_restore(cfg, args):
    client = args.machine or cfg["host"]
    repo = client_repo(cfg, client)
    snap = pick_snapshot(cfg, repo, client, args.snapshot, args.date)
    when = local(parse_time(snap["time"]))
    paths = None
    if args.what:
        paths = []
        for w in args.what:
            paths += resolve_what(cfg, w)
    includes = includes_for(cfg, snap, paths) if paths else None
    inc_args = sum((["--include", i] for i in includes), []) if includes else []

    if not args.in_place:
        if args.to:
            target = Path(args.to)
        else:
            target = (cfg["_state"] / "restored" /
                      f"{client}-{parse_time(snap['time']).astimezone().strftime('%Y-%m-%d-%H%M')}-{snap['short_id']}")
        target.mkdir(parents=True, exist_ok=True)
        say(f"Restoring {client}'s backup from {when} ({snap['short_id']}) into {target} ...")
        repo.run(cfg, ["restore", snap["id"], "--target", str(target)] + inc_args, quiet=True)
        counts, problems, notes = verify_tree(target)
        say(f"Done: {counts['files']} files. Nothing in use was touched.")
        for p in problems + notes:
            say(f"  ! {p}")
        dbs = staged_dbs_in(cfg, includes)
        if dbs:
            say("Databases are under " + str(target) + str(cfg["_state"] / "staging") + "/...")
        say("Copy back what you need, e.g.\n"
            f"  sudo cp -a {target}<path> <path>\n"
            f"or put a whole backup back with: sudo kid-backup restore {client} "
            f"--snapshot {snap['short_id']} --in-place")
        return 0

    # ---- in place: overwrite live files with the backup's versions
    if client != cfg["host"]:
        raise Fail(f"--in-place only restores this machine ({cfg['host']}). Restore {client}'s "
                   f"backup on {client} itself, or use --to and copy the files across.")
    what = ", ".join(paths) if paths else "everything in the backup"
    say(f"This puts back {what}\nas it was on {when} (backup {snap['short_id']}).")
    say("Files changed since then are overwritten; files that are new since then are kept.")
    if not args.yes:
        if not sys.stdin.isatty():
            raise Fail("add --yes to confirm (no terminal to ask on)")
        if input("Go ahead? Type yes: ").strip().lower() != "yes":
            say("Nothing changed.")
            return 1

    # A safety backup first, so this restore can itself be undone.
    say("Taking a safety backup of how things are now...")
    t0 = now()
    cmd_run(cfg, argparse.Namespace(wait=0, tag="pre-restore"))
    st = read_status(cfg, "backup") or {}
    safety = st.get("snapshot") if st.get("lastSuccess") and parse_time(st["lastSuccess"]) >= t0 else None
    if not safety:
        raise Fail("couldn't take the safety backup first, so nothing was changed")

    stopped = []
    for unit in cfg.get("stopForRestore", []):
        if subprocess.run(["systemctl", "is-active", "--quiet", unit]).returncode == 0:
            systemctl("stop", unit)
            stopped.append(unit)
    try:
        repo.run(cfg, ["restore", snap["id"], "--target", "/", "--overwrite", "if-changed"] + inc_args,
                 quiet=True)
        for staged, live in staged_dbs_in(cfg, includes):
            if not os.path.exists(staged):
                continue
            st = os.stat(live) if os.path.exists(live) else None
            for suffix in ("-wal", "-shm", "-journal"):
                if os.path.exists(live + suffix):
                    os.remove(live + suffix)
            shutil.copy2(staged, live + ".restoring")
            if st:
                os.chown(live + ".restoring", st.st_uid, st.st_gid)
                os.chmod(live + ".restoring", st.st_mode & 0o7777)
            os.replace(live + ".restoring", live)
            say(f"Put back database {live}")
    finally:
        for unit in stopped:
            systemctl("start", unit)
    say("Restored.")
    if safety:
        say(f"To undo, put back the safety backup: sudo kid-backup restore --snapshot {str(safety)[:8]} --in-place")
    return 0


# --------------------------------------------------------- list / browsing

def cmd_list(cfg, args):
    client = args.machine or cfg["host"]
    repo = client_repo(cfg, client)
    snaps = repo.snapshots(cfg, host=client)
    if not snaps:
        say(f"No backups of {client} yet.")
        return 0
    say(f"Backups of {client} ({len(snaps)}), oldest first:")
    for s in snaps:
        summ = s.get("summary") or {}
        tags = ",".join(t for t in s.get("tags", []) if t != "auto")
        say(f"  {s['short_id']}  {local(parse_time(s['time']))}  "
            f"{summ.get('total_files_processed', '?'):>6} files"
            + (f"  [{tags}]" if tags else ""))
    return 0


def cmd_files(cfg, args):
    client = args.machine or cfg["host"]
    repo = client_repo(cfg, client)
    snap = pick_snapshot(cfg, repo, client, args.snapshot, args.date)
    path = resolve_what(cfg, args.path)[0] if args.path else "/"
    p = repo.run(cfg, ["ls", "--no-lock", "--json", snap["id"], path], capture=True)
    say(f"{client}, {local(parse_time(snap['time']))} ({snap['short_id']}): {path}")
    for line in p.stdout.splitlines():
        try:
            n = json.loads(line)
        except json.JSONDecodeError:
            continue
        if n.get("struct_type") != "node" or n.get("path") == path:
            continue
        mark = "/" if n["type"] == "dir" else ""
        size = human_size(n["size"]) if n.get("size") is not None and n["type"] == "file" else ""
        mtime = local(parse_time(n["mtime"])) if n.get("mtime") else ""
        say(f"  {mtime:22} {size:>9}  {n['name']}{mark}")
    return 0


def cmd_find(cfg, args):
    client = args.machine or cfg["host"]
    repo = client_repo(cfg, client)
    p = repo.run(cfg, ["find", "--no-lock", "--host", client, args.pattern], capture=True)
    say(p.stdout.strip() or "Nothing matches.")
    return 0


# ------------------------------------------------------------------ status

def write_metrics(cfg):
    """Prometheus textfile metrics (node exporter), when monitoring is on."""
    d = cfg.get("metricsDir")
    if not d:
        return
    lines = ["# HELP kid_backup_ok 1 when the last run of each kid-backup job worked.",
             "# TYPE kid_backup_ok gauge"]
    for name in ["backup", "maintain", "drill"] + [f"copy-{c['name']}" for c in cfg["copies"]]:
        st = read_status(cfg, name)
        if st is None:
            continue
        ok = st.get("ok")
        if ok is None and "repos" in st:
            ok = all(r.get("ok") for r in st["repos"].values())
        lines.append(f'kid_backup_ok{{job="{name}"}} {1 if ok else 0}')
        ls = st.get("lastSuccess") or (st.get("updated") if ok else None)
        if ls:
            lines.append(f'kid_backup_last_success_seconds{{job="{name}"}} {parse_time(ls).timestamp():.0f}')
    try:
        Path(d).mkdir(parents=True, exist_ok=True)
        tmp = Path(d) / ".kid_backup.prom.tmp"
        tmp.write_text("\n".join(lines) + "\n")
        os.chmod(tmp, 0o644)
        tmp.replace(Path(d) / "kid_backup.prom")
    except OSError:
        pass


def uncovered_state(cfg):
    """State folders under /var/lib that no backup path covers and that
    aren't on the ignore list: new apps whose data might need adding."""
    covered = [real(p).rstrip("/") for p in cfg["paths"]] + [real(p) for p in cfg.get("sqlite", [])]
    ignore = set(cfg.get("stateIgnore", []))
    out = []
    for root in ("/var/lib", "/var/lib/private"):
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for n in names:
            p = os.path.join(root, n)
            if n in ignore or n.startswith(".") or os.path.islink(p) or not os.path.isdir(p):
                continue
            if p == "/var/lib/private":
                continue
            if any(c == p or c.startswith(p + "/") or p.startswith(c + "/") for c in covered):
                continue
            out.append(p)
    return out


def cmd_status(cfg, args):
    warnings = []
    summary = {"machines": {}, "copies": {}, "warnings": warnings}
    clients = cfg["clients"] if cfg["role"] == "server" else [cfg["host"]]
    say("Backups")
    for client in clients:
        stale_h = cfg["staleHours"].get(client, cfg["staleHours"].get("*", 72))
        if cfg["role"] == "laptop" and (os.geteuid() != 0 or not server_up(cfg)):
            # Away from home, or not root: what the last run recorded.
            st = read_status(cfg, "backup") or {}
            last = parse_time(st["lastSuccess"]) if st.get("lastSuccess") else None
            flag = last is None or (now() - last).total_seconds() > stale_h * 3600
            say(f"{'!' if flag else ' '} {client:10} last backup {ago(last)}"
                + (f" ({local(last)})" if last else "")
                + (f"; last try: {st.get('result')}" if st.get("result") not in (None, "ok") else ""))
            if flag:
                warnings.append(f"{client} has not been backed up for more than {stale_h} hours")
            continue
        try:
            repo = client_repo(cfg, client)
            snaps = repo.snapshots(cfg, host=client, latest=True) if repo.exists(cfg) else []
            last = parse_time(snaps[-1]["time"]) if snaps else None
            line = f"  {client:10} last backup {ago(last)}" + (f" ({local(last)})" if last else "")
            if last is None or (now() - last).total_seconds() > stale_h * 3600:
                warnings.append(f"{client} has not been backed up for more than {stale_h} hours")
                line = "! " + line[2:]
            say(line)
            summary["machines"][client] = {"last": last.isoformat() if last else None}
        except Fail as e:
            warnings.append(f"{client}: {e}")
            say(f"! {client:10} can't read its backups: {e}")
    st = read_status(cfg, "backup")
    if st and not st.get("ok") and st.get("result") not in ("server unreachable",):
        warnings.append(f"last backup run on {cfg['host']}: {st.get('result')}")
    if st and st.get("result") == "incomplete":
        say(f"  (last run on {cfg['host']} skipped unreadable files; see journalctl -u kid-backup)")

    if cfg["role"] == "server":
        m = read_status(cfg, "maintain")
        if m:
            bad = [c for c, r in m["repos"].items() if not r["ok"]]
            say(f"  tidy+check  {'OK' if not bad else 'FAILED for ' + ', '.join(bad)}, {ago(parse_time(m['updated']))}")
            if bad:
                warnings.append("repository check failed for " + ", ".join(bad))
        d = read_status(cfg, "drill")
        if d:
            bad = [c for c, r in d["repos"].items() if not r["ok"]]
            say(f"  restore drill {'passed' if not bad else 'FAILED for ' + ', '.join(bad)}, {ago(parse_time(d['updated']))}")
            if bad:
                warnings.append("restore drill failed for " + ", ".join(bad))
            if (now() - parse_time(d["updated"])).days > 10:
                warnings.append("the weekly restore drill hasn't run for over 10 days")
        else:
            say("  restore drill: not run yet (weekly; or run `sudo kid-backup drill`)")

        say("Second copies")
        if not cfg["copies"]:
            say("  none set up: everything is on llama's OS disk only")
            warnings.append("no second copy: one disk failure on llama loses the history")
        for copy in cfg["copies"]:
            c = read_status(cfg, f"copy-{copy['name']}")
            last = parse_time(c["lastSuccess"]) if c and c.get("lastSuccess") else None
            limit = copy.get("staleDays", 3 if not copy.get("usbLabel") else 31)
            flag = last is None or (now() - last).days > limit
            kind = f"USB disk {copy['usbLabel']}" if copy.get("usbLabel") else copy["repository"]
            say(f"{'!' if flag else ' '} {copy['name']:10} last updated {ago(last)}  ({kind})")
            why = not_set_up(copy)
            if why:
                warnings.append(f"second copy {copy['name']}: {why}")
            elif flag:
                warnings.append(f"second copy {copy['name']} is more than {limit} days old"
                                + (" (plug the USB disk into llama)" if copy.get("usbLabel") else ""))
            summary["copies"][copy["name"]] = {"lastSuccess": last.isoformat() if last else None}

        un = uncovered_state(cfg)
        if un:
            say("Not backed up (fine if it's cache or can be rebuilt; else add it to backup paths):")
            for p in un:
                say(f"    {p}")
        summary["notBackedUp"] = un

    say()
    if warnings:
        say("Needs a look:")
        for w in warnings:
            say(f"  ! {w}")
    else:
        say("All good.")
    if os.geteuid() == 0:
        write_status(cfg, "summary", summary)
        write_metrics(cfg)
    return 1 if warnings else 0


# ------------------------------------------------------------------- setup

def mkpasswd_bcrypt(cfg, password):
    p = subprocess.run([cfg["mkpasswd"], "-m", "bcrypt", "-R", "10", "-s"],
                       input=password, text=True, capture_output=True, check=True)
    return p.stdout.strip()


def cmd_setup(cfg, args):
    """Create passwords, the REST server's logins and the laptop join files
    (llama, at every boot; only adds what is missing)."""
    if cfg["role"] != "server":
        raise Fail("setup runs on the server (llama) only")
    s = cfg["_secrets"]
    s.mkdir(mode=0o750, parents=True, exist_ok=True)
    os.chown(s, os.geteuid(), grp.getgrnam(cfg["serverUser"]).gr_gid)
    os.chmod(s, 0o750)
    for client in cfg["clients"]:
        rp = s / f"{client}.repo-password"
        if not rp.exists():
            write_secret(rp, random_secret() + "\n", 0o640, cfg["serverUser"])
            say(f"made a repository password for {client}")
        hp = s / f"{client}.http-password"
        if not hp.exists():
            write_secret(hp, random_secret() + "\n")
    cp = s / "copies.repo-password"
    if not cp.exists():
        write_secret(cp, random_secret() + "\n")

    # REST server logins, rebuilt only when a client is missing from it.
    ht = Path(cfg["serverDir"]) / ".htpasswd"
    have = set()
    if ht.exists():
        have = {line.split(":", 1)[0] for line in ht.read_text().splitlines() if ":" in line}
    if have != set(cfg["clients"]):
        lines = [f"{c}:{mkpasswd_bcrypt(cfg, (s / f'{c}.http-password').read_text().strip())}"
                 for c in cfg["clients"]]
        tmp = ht.with_name(".htpasswd.tmp")
        tmp.write_text("\n".join(lines) + "\n")
        r = pwd.getpwnam(cfg["serverUser"])
        os.chown(tmp, r.pw_uid, r.pw_gid)
        os.chmod(tmp, 0o600)
        tmp.replace(ht)
        say("updated the backup server's logins")

    # What a laptop needs to join, readable by the parent (wheel) so it can
    # be fetched with plain ssh, no root login.
    jd = Path(cfg["joinDir"])
    jd.mkdir(mode=0o750, parents=True, exist_ok=True)
    os.chown(jd, os.geteuid(), grp.getgrnam(cfg["joinGroup"]).gr_gid)
    for client in cfg["clients"]:
        if client == cfg["host"]:
            continue
        body = (f"# kid-backup join file for {client}. Keep private.\n"
                f"RESTIC_REST_USERNAME={client}\n"
                f"RESTIC_REST_PASSWORD={(s / f'{client}.http-password').read_text().strip()}\n"
                f"RESTIC_PASSWORD={(s / f'{client}.repo-password').read_text().strip()}\n")
        f = jd / f"{client}.env"
        if not f.exists() or f.read_text() != body:
            write_secret(f, body, 0o640, cfg["joinGroup"])
    return 0


def cmd_join(cfg, args):
    """Laptop: store llama's join file (piped in) and run a first backup."""
    if cfg["role"] != "laptop":
        raise Fail("join runs on the laptop")
    data = sys.stdin.read()
    if not data.strip():
        raise Fail("nothing came in on stdin. Run:\n  "
                   f"ssh {cfg['parent']}@{cfg['serverName']} cat {cfg['joinDir']}/{cfg['host']}.env | sudo kid-backup join")
    tmp = Path(tempfile.mkdtemp()) / "env"
    tmp.write_text(data)
    e = read_env_file(tmp)
    shutil.rmtree(tmp.parent)
    need = {"RESTIC_REST_USERNAME", "RESTIC_REST_PASSWORD", "RESTIC_PASSWORD"}
    if not need <= set(e):
        raise Fail("that doesn't look like a kid-backup join file")
    if e["RESTIC_REST_USERNAME"] != cfg["host"]:
        raise Fail(f"that join file is for {e['RESTIC_REST_USERNAME']}, this is {cfg['host']}")
    cfg["_state"].mkdir(parents=True, exist_ok=True)
    write_secret(cfg["_state"] / "server.env", "".join(f"{k}={e[k]}\n" for k in sorted(need)))
    say(f"Joined {cfg['serverName']}'s backups. Running the first backup now...")
    return cmd_run(cfg, argparse.Namespace(wait=30, tag="auto"))


def cmd_recovery_sheet(cfg, args):
    """Everything needed to get the backups back without this machine."""
    if cfg["role"] != "server":
        raise Fail("run this on llama")
    s = cfg["_secrets"]
    say("KID-BACKUP RECOVERY SHEET  (print it, keep it somewhere safe and private)")
    say(f"Made {local(now())}. Restic (restic.net) reads these on any computer.\n")
    say("Repository passwords:")
    for c in cfg["clients"]:
        say(f"  {c:10} {(s / f'{c}.repo-password').read_text().strip()}")
    say(f"  copies     {(s / 'copies.repo-password').read_text().strip()}   (every second copy)\n")
    say("Where the backups are:")
    say(f"  llama's own disk:  {cfg['serverDir']}/<machine>   (password: that machine's)")
    for copy in cfg["copies"]:
        if copy.get("usbLabel"):
            say(f"  {copy['name']}: USB disk labelled {copy['usbLabel']}, folder kid-backup/<machine>")
        else:
            say(f"  {copy['name']}: {copy['repository']}/<machine>")
            if copy.get("environmentFile") and os.path.exists(copy["environmentFile"]):
                say(f"    access keys ({copy['environmentFile']}):")
                for k, v in read_env_file(copy["environmentFile"]).items():
                    say(f"      {k}={v}")
    say("\nGetting files back on another computer (install restic first):")
    say("  restic -r <where>/<machine> snapshots")
    say("  restic -r <where>/<machine> restore latest --target ./restored")
    say("  (for a cloud copy, export its access keys first; the password is the 'copies' one)")
    say("On a rebuilt llama: put the passwords back in "
        f"{s}/<machine>.repo-password and copies.repo-password before the first boot's setup.")
    return 0


# -------------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="kid-backup",
        description="Backups of the child's work (diary, chats, drawings, progress).",
        epilog="Everyday: `kid-backup status`, `kid-backup list`, "
               "`sudo kid-backup restore drawings --date 2026-12-20`.")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("status", help="when each machine was last backed up, and anything wrong")
    p.set_defaults(fn=cmd_status)

    p = sub.add_parser("list", help="list the backups of a machine")
    p.add_argument("machine", nargs="?")
    p.set_defaults(fn=cmd_list)

    p = sub.add_parser("files", help="show what's in a backup")
    p.add_argument("machine", nargs="?")
    p.add_argument("path", nargs="?", help="folder, or a name like drawings/diary")
    p.add_argument("--snapshot")
    p.add_argument("--date", help="the last backup on or before this day (YYYY-MM-DD)")
    p.set_defaults(fn=cmd_files)

    p = sub.add_parser("find", help="find a file by name in every backup")
    p.add_argument("pattern", help="e.g. '*2026-12-20*'")
    p.add_argument("--machine")
    p.set_defaults(fn=cmd_find)

    p = sub.add_parser("restore", help="get files back (into a folder, or --in-place)")
    p.add_argument("what", nargs="*", help="names (drawings, diary, ...) or paths; default all")
    p.add_argument("--machine", help="whose backup (default this machine)")
    p.add_argument("--snapshot")
    p.add_argument("--date", help="the last backup on or before this day/time (YYYY-MM-DD[THH:MM])")
    p.add_argument("--to", help="folder to restore into (default under /var/lib/kid-backup/restored)")
    p.add_argument("--in-place", action="store_true",
                   help="put the files back where they belong (safety backup first)")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(fn=cmd_restore)

    p = sub.add_parser("run", help="back up this machine now")
    p.add_argument("--wait", type=int, default=0, help="seconds to wait for the server")
    p.add_argument("--tag", default="manual")
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("drill", help="test-restore the latest backups now")
    p.add_argument("--local-only", action="store_true", help="skip the second copies")
    p.set_defaults(fn=cmd_drill)

    p = sub.add_parser("copy", help="update the second copies now")
    p.add_argument("name", nargs="?")
    p.set_defaults(fn=cmd_copy)

    p = sub.add_parser("maintain", help=argparse.SUPPRESS)
    p.set_defaults(fn=cmd_maintain)
    p = sub.add_parser("setup", help=argparse.SUPPRESS)
    p.set_defaults(fn=cmd_setup)

    p = sub.add_parser("join", help="laptop: join llama's backups (join file on stdin)")
    p.set_defaults(fn=cmd_join)

    p = sub.add_parser("recovery-sheet", help="print the passwords and steps to recover without llama")
    p.set_defaults(fn=cmd_recovery_sheet)

    sub.add_parser("help")
    a = ap.parse_args(argv)
    if a.cmd in (None, "help"):
        ap.print_help()
        return 0
    try:
        cfg = load_config()
        known = cfg["clients"] if cfg["role"] == "server" else [cfg["host"]]
        if a.cmd == "restore" and a.what and a.machine is None:
            if a.what[0] in known:
                a.machine = a.what.pop(0)
        if a.cmd in ("files", "list") and a.machine and a.machine not in known:
            if a.cmd == "files" and a.path is None:
                a.machine, a.path = None, a.machine
            else:
                raise Fail(f"unknown machine {a.machine!r}; known: {', '.join(known)}")
        if getattr(a, "machine", None) and cfg["role"] == "server":
            # named restores refer to that machine's names
            cfg["named"] = cfg.get("namedByMachine", {}).get(a.machine, cfg.get("named", {}))
        return a.fn(cfg, a)
    except Fail as e:
        print(f"kid-backup: {e}", file=sys.stderr)
        return 2
    except PermissionError as e:
        print(f"kid-backup: {e}\n(try sudo)", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
