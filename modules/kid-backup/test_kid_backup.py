#!/usr/bin/env python3
"""End-to-end test of kid-backup with real restic and rest-server.

Builds a fake llama (server) and kidbook (laptop) in a temporary folder,
starts an append-only, private-repos rest-server, and runs the real
commands: setup, join, run, status, list, files, find, restore (to a folder
and in place), maintain, copy, drill, recovery-sheet. Also checks that the
laptop can neither read llama's backups nor delete its own.

Needs restic, rest-server and mkpasswd on PATH (or RESTIC, REST_SERVER,
MKPASSWD), e.g. in the llama-box checkout:
  nix shell nixpkgs#restic nixpkgs#restic-rest-server nixpkgs#mkpasswd \\
    -c python3 -I modules/kid-backup/test_kid_backup.py
"""

import contextlib
import grp
import io
import json
import os
import pwd
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import importlib.util  # noqa: E402

spec = importlib.util.spec_from_file_location("kid_backup", HERE / "kid-backup.py")
kb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kb)

RESTIC = os.environ.get("RESTIC") or shutil.which("restic")
REST_SERVER = os.environ.get("REST_SERVER") or shutil.which("rest-server")
MKPASSWD = os.environ.get("MKPASSWD") or shutil.which("mkpasswd")

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def png(path, n):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(PNG + bytes([n]) * 100)


@unittest.skipUnless(RESTIC and REST_SERVER and MKPASSWD, "needs restic, rest-server and mkpasswd")
class EndToEnd(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="kid-backup-test-"))
        t = cls.tmp
        me = pwd.getpwuid(os.geteuid()).pw_name
        mygroup = grp.getgrgid(os.getegid()).gr_name
        port = free_port()

        # --- fake llama state: DynamicUser-style symlinked state dir
        private = t / "llama/var/lib/private/open-webui/data"
        (private / "journal/acct1").mkdir(parents=True)
        (private / "cache/whisper").mkdir(parents=True)
        (private / "cache/whisper/model.bin").write_bytes(b"x" * 1000)
        (t / "llama/var/lib/open-webui").symlink_to(t / "llama/var/lib/private/open-webui")
        (private / "journal/acct1/2026-12-16.json").write_text(json.dumps({"said": ["I saw a koala"]}))
        png(private / "journal/acct1/pictures/2026-12-16_101500.png", 1)
        db = private / "webui.db"
        c = sqlite3.connect(db)
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("CREATE TABLE chat (id INTEGER PRIMARY KEY, body TEXT)")
        c.execute("INSERT INTO chat (body) VALUES ('why is the sky blue?')")
        c.commit()
        cls.live_db = c  # kept open, like Open WebUI does

        # --- fake kidbook home
        home = t / "kidbook/home/kid"
        png(home / "Pictures/Sketchbook/page-001.png", 1)
        png(home / "Pictures/Sketchbook/page-002.png", 2)
        png(home / ".tuxpaint/saved/rainbow.png", 3)
        (home / ".cache/fontconfig").mkdir(parents=True)
        (home / ".cache/fontconfig/big").write_bytes(b"c" * 5000)

        base = {
            "cacheDir": str(t / "cache"),
            "restic": RESTIC, "mkpasswd": MKPASSWD,
            "serverName": "llama", "parent": me,
            "joinGroup": mygroup, "serverUser": me,
            "keep": {"hourly": 48, "daily": 60, "weekly": 26, "monthly": 36, "yearly": 50},
            "drillReadData": "100%", "metricsDir": None, "stopForRestore": [],
            "stateIgnore": [],
        }
        llama_state = t / "llama/var/lib/kid-backup"
        cls.server = dict(base, role="server", host="llama",
                          stateDir=str(llama_state), serverDir=str(llama_state / "server"),
                          joinDir=str(llama_state / "join"),
                          url=f"http://127.0.0.1:{port}",
                          clients=["llama", "kidbook"],
                          paths=[str(t / "llama/var/lib/open-webui/data"), str(t / "llama/var/lib/storybook")],
                          sqlite=[str(t / "llama/var/lib/open-webui/data/webui.db")],
                          exclude=[str(t / "llama/var/lib/open-webui/data/cache")],
                          named={"diary": [str(t / "llama/var/lib/open-webui/data/journal")],
                                 "chats": [str(t / "llama/var/lib/open-webui/data/webui.db")]},
                          namedByMachine={"kidbook": {"drawings": [str(home / "Pictures/Sketchbook")]}},
                          copies=[{"name": "cloud", "repository": str(t / "cloud"),
                                   "environmentFile": None, "usbLabel": None, "staleDays": 3}],
                          staleHours={"llama": 26, "*": 72})
        cls.laptop = dict(base, role="laptop", host="kidbook",
                          stateDir=str(t / "kidbook/var/lib/kid-backup"),
                          serverDir="/nonexistent", joinDir=str(llama_state / "join"),
                          url=f"http://127.0.0.1:{port}",
                          clients=["kidbook"], paths=[str(home)], sqlite=[],
                          exclude=[str(home / ".cache")],
                          named={"drawings": [str(home / "Pictures/Sketchbook")]},
                          namedByMachine={}, copies=[], staleHours={"*": 72})
        cls.home = home
        cls.private = private
        for name, cfg in (("server", cls.server), ("laptop", cls.laptop)):
            p = t / f"{name}.json"
            p.write_text(json.dumps(cfg))
            cfg["_path"] = p
        Path(cls.server["serverDir"]).mkdir(parents=True)

        # setup first (writes .htpasswd), then the server, like the units.
        out, rc = cls.kb(cls.server, "setup")
        assert rc == 0, out
        cls.rest = subprocess.Popen(
            [REST_SERVER, "--path", cls.server["serverDir"], "--listen", f"127.0.0.1:{port}",
             "--append-only", "--private-repos"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.rest.terminate()
        cls.rest.wait()
        cls.live_db.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @staticmethod
    def kb(cfg, *argv, stdin=None):
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"KID_BACKUP_CONFIG": str(cfg["_path"])}), \
                mock.patch.object(kb, "CONFIG", cfg["_path"]), \
                contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf), \
                mock.patch("sys.stdin", io.StringIO(stdin or "")):
            rc = kb.main(list(argv))
        return buf.getvalue(), rc

    def join_laptop(self):
        if (Path(self.laptop["stateDir"]) / "server.env").exists():
            return
        joinfile = Path(self.server["joinDir"]) / "kidbook.env"
        out, rc = self.kb(self.laptop, "join", stdin=joinfile.read_text())
        self.assertEqual(rc, 0, out)

    # Tests run in name order: t1, t2, ...

    def test_t1_setup_made_secrets(self):
        s = Path(self.server["stateDir"]) / "secrets"
        for f in ("llama.repo-password", "kidbook.repo-password", "kidbook.http-password", "copies.repo-password"):
            self.assertTrue((s / f).exists(), f)
        self.assertEqual(oct((s / "kidbook.http-password").stat().st_mode & 0o777), "0o600")
        ht = (Path(self.server["serverDir"]) / ".htpasswd").read_text()
        self.assertIn("kidbook:$2b$", ht)
        before = ht
        out, rc = self.kb(self.server, "setup")  # idempotent
        self.assertEqual((Path(self.server["serverDir"]) / ".htpasswd").read_text(), before)

    def test_t2_laptop_before_join(self):
        out, rc = self.kb(self.laptop, "run")
        self.assertEqual(rc, 0)
        self.assertIn("Not joined", out)

    def test_t3_join_and_first_backup(self):
        self.join_laptop()
        out, rc = self.kb(self.laptop, "list")
        self.assertEqual(rc, 0, out)
        self.assertIn("Backups of kidbook (1)", out)
        out, rc = self.kb(self.laptop, "files", str(self.home))
        self.assertIn("Pictures/", out)
        self.assertNotIn(".cache", out)  # excluded

    def test_t4_server_backup_sqlite_staged(self):
        out, rc = self.kb(self.server, "run")
        self.assertEqual(rc, 0, out)
        out, rc = self.kb(self.server, "find", "webui.db")
        self.assertIn("/staging/", out)
        # the live file (and its WAL) are not in the backup, only the staged copy
        self.assertFalse([l for l in out.splitlines() if l.startswith(str(self.private))], out)
        out, rc = self.kb(self.server, "find", "model.bin")
        self.assertIn("Nothing matches", out)  # cache excluded

    def test_t5_laptop_cannot_touch_others_or_delete(self):
        self.join_laptop()
        e = kb.read_env_file(Path(self.laptop["stateDir"]) / "server.env")
        env = dict(os.environ, RESTIC_REST_USERNAME=e["RESTIC_REST_USERNAME"],
                   RESTIC_REST_PASSWORD=e["RESTIC_REST_PASSWORD"], RESTIC_PASSWORD="whatever",
                   RESTIC_CACHE_DIR=str(self.tmp / "cache/x"))
        p = subprocess.run([RESTIC, "-r", f"{self.server['url'].replace('http', 'rest:http')}/llama/",
                            "snapshots"], env=env, capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("401", p.stderr + p.stdout)
        env["RESTIC_PASSWORD"] = e["RESTIC_PASSWORD"]
        p = subprocess.run([RESTIC, "-r", f"{self.server['url'].replace('http', 'rest:http')}/kidbook/",
                            "forget", "--keep-last", "0", "--unsafe-allow-remove-all", "--prune"],
                           env=env, capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0, "append-only must refuse deletes")
        out, _ = self.kb(self.laptop, "list")
        self.assertNotIn("No backups", out)

    def test_t6_restore_deleted_drawing_to_folder(self):
        self.join_laptop()
        self.kb(self.laptop, "run")
        (self.home / "Pictures/Sketchbook/page-002.png").unlink()
        out, rc = self.kb(self.laptop, "run")
        self.assertEqual(rc, 0, out)
        out, rc = self.kb(self.laptop, "list")
        first = [line.split()[0] for line in out.splitlines() if line.startswith("  ")][0]
        dest = self.tmp / "restored-drawings"
        out, rc = self.kb(self.laptop, "restore", "drawings", "--snapshot", first, "--to", str(dest))
        self.assertEqual(rc, 0, out)
        got = dest / str(self.home / "Pictures/Sketchbook/page-002.png").lstrip("/")
        self.assertTrue(got.exists(), out)
        self.assertFalse((dest / str(self.home / ".tuxpaint").lstrip("/")).exists(), "only drawings")
        self.assertFalse((self.home / "Pictures/Sketchbook/page-002.png").exists(), "live untouched")

    def test_t7_restore_in_place_with_safety_backup(self):
        self.join_laptop()
        self.kb(self.laptop, "run")
        out, _ = self.kb(self.laptop, "list")
        ids = [line.split()[0] for line in out.splitlines() if line.startswith("  ")]
        (self.home / "Pictures/Sketchbook/page-001.png").write_bytes(b"scribbled over")
        png(self.home / "Pictures/Sketchbook/page-003.png", 9)  # new since: must stay
        out, rc = self.kb(self.laptop, "restore", "drawings", "--snapshot", ids[0], "--in-place", "--yes")
        self.assertEqual(rc, 0, out)
        self.assertTrue((self.home / "Pictures/Sketchbook/page-001.png").read_bytes().startswith(PNG))
        self.assertTrue((self.home / "Pictures/Sketchbook/page-002.png").exists())
        self.assertTrue((self.home / "Pictures/Sketchbook/page-003.png").exists())
        self.assertIn("To undo", out)
        out, _ = self.kb(self.laptop, "list")
        self.assertIn("[pre-restore]", out)

    def test_t8_server_restores_chats_db_in_place(self):
        self.kb(self.server, "run")
        self.live_db.execute("DELETE FROM chat")
        self.live_db.commit()
        out, rc = self.kb(self.server, "restore", "chats", "--in-place", "--yes", "--date", "2099-01-01")
        self.assertEqual(rc, 0, out)
        c = sqlite3.connect(self.private / "webui.db")
        rows = c.execute("SELECT body FROM chat").fetchall()
        c.close()
        self.assertEqual(rows, [("why is the sky blue?",)], out)
        # Reopen our "app" connection: the file was replaced underneath it.
        type(self).live_db.close()
        type(self).live_db = sqlite3.connect(self.private / "webui.db")

    def test_t8b_server_restores_laptop_drawings_by_name(self):
        out, rc = self.kb(self.server, "restore", "kidbook", "drawings", "--to", str(self.tmp / "from-llama"))
        self.assertEqual(rc, 0, out)
        self.assertTrue(any((self.tmp / "from-llama").rglob("page-001.png")), out)
        out, rc = self.kb(self.server, "restore", "kidbook", "drawings", "--in-place", "--yes")
        self.assertNotEqual(rc, 0)
        self.assertIn("only restores this machine", out)

    def test_t9_maintain_copy_drill_status(self):
        self.join_laptop()
        self.kb(self.server, "run")
        out, rc = self.kb(self.server, "maintain")
        self.assertEqual(rc, 0, out)
        out, rc = self.kb(self.server, "copy")
        self.assertEqual(rc, 0, out)
        self.assertTrue((self.tmp / "cloud/kidbook/config").exists())
        self.assertTrue((self.tmp / "cloud/llama/config").exists())
        out, rc = self.kb(self.server, "drill")
        d = json.loads((Path(self.server["stateDir"]) / "status/drill.json").read_text())
        self.assertEqual(rc, 0, json.dumps(d, indent=1))
        self.assertTrue(d["ok"], d)
        self.assertIn("kidbook@cloud", d["repos"])
        self.assertGreaterEqual(d["repos"]["llama"]["counts"]["sqlite"], 1)
        self.assertGreaterEqual(d["repos"]["kidbook"]["counts"]["images"], 2)
        out, rc = self.kb(self.server, "status")
        self.assertIn("restore drill passed", out)
        self.assertIn("All good", out)
        self.assertEqual(rc, 0, out)

    def test_t9b_drill_catches_corruption(self):
        counts, problems, notes = kb.verify_tree(self.home / "Pictures")
        self.assertEqual(problems, [])
        bad = self.tmp / "bad"
        bad.mkdir(exist_ok=True)
        (bad / "x.png").write_bytes(b"not a png")
        (bad / "d.json").write_text("{broken")
        (bad / "c.db").write_bytes(b"SQLite format 3\x00" + b"\x00" * 200)
        counts, problems, notes = kb.verify_tree(bad)
        self.assertEqual(len(problems), 1, problems)  # the database fails the drill
        self.assertEqual(len(notes), 2, notes)        # odd files are reported only

    def test_t9c_recovery_sheet(self):
        out, rc = self.kb(self.server, "recovery-sheet")
        self.assertEqual(rc, 0)
        pw = (Path(self.server["stateDir"]) / "secrets/kidbook.repo-password").read_text().strip()
        self.assertIn(pw, out)
        self.assertIn("cloud", out)

    def test_ta_stale_and_missing_copy_warn(self):
        st = Path(self.server["stateDir"]) / "status/copy-cloud.json"
        d = json.loads(st.read_text())
        d["lastSuccess"] = "2020-01-01T00:00:00+00:00"
        st.write_text(json.dumps(d))
        out, rc = self.kb(self.server, "status")
        self.assertEqual(rc, 1)
        self.assertIn("second copy cloud is more than 3 days old", out)

    def test_tb_server_down_laptop_skips_quietly(self):
        cfg = dict(self.laptop, url="http://127.0.0.1:1")
        p = self.tmp / "laptop-down.json"
        p.write_text(json.dumps({k: v for k, v in cfg.items() if k != "_path"}))
        cfg["_path"] = p
        self.join_laptop()
        out, rc = self.kb(cfg, "run")
        self.assertEqual(rc, 0, out)
        self.assertIn("isn't reachable", out)
        out, rc = self.kb(cfg, "status")
        self.assertIn("last backup", out)


class Small(unittest.TestCase):
    def test_cloud_placeholder_is_idle_not_failing(self):
        self.assertIn("not set up", kb.not_set_up({"name": "cloud", "repository": "b2:CHANGE-ME:x"}))
        self.assertIn("missing", kb.not_set_up({"name": "cloud", "repository": "b2:b:x",
                                                "environmentFile": "/nonexistent/cloud.env"}))
        self.assertIsNone(kb.not_set_up({"name": "usb", "usbLabel": "kid-backup"}))

    def test_exclude_patterns_follow_symlinks(self):
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "private/app/cache").mkdir(parents=True)
            (Path(t) / "app").symlink_to(Path(t) / "private/app")
            real = os.path.realpath(t)
            self.assertEqual(kb.real_pattern(f"{t}/app/cache"), f"{real}/private/app/cache")
            self.assertEqual(kb.real_pattern(f"{t}/app/*/x"), f"{real}/private/app/*/x")
            self.assertEqual(kb.real_pattern("*.lock"), "*.lock")


if __name__ == "__main__":
    unittest.main(verbosity=2)
