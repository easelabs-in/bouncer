import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

import bouncer_history as history


def sample(mb, ok=True, estimate=1024):
    return dict(mb=mb, ok=ok, estimate=estimate, cpu=1.5, seconds=8)


class Forecast(unittest.TestCase):
    def test_warmup_and_feedback(self):
        rows = [sample(100)] * 48
        for count, peak in [(0, 1024), (2, 1024), (3, 130), (6, 120)]:
            self.assertEqual(history.forecast(rows[:count], 1024)["peak"], peak)
        mature = history.forecast(rows, 1024)
        self.assertEqual(mature["confidence"], "high")
        self.assertEqual((mature["cpu"], mature["seconds"]), (1.5, 8))
        spike = history.forecast([sample(500, estimate=110)] + rows, 1024)
        self.assertGreaterEqual(spike["peak"], 650)
        self.assertEqual(spike["confidence"], "low")

    def test_incomplete_samples_only_raise_reservation(self):
        rows = [sample(200)] * 5
        for failed in (1, 500):
            result = history.forecast([sample(failed, False)] + rows, 1024)
            self.assertGreaterEqual(result["peak"], max(260, failed))
            self.assertEqual(result["count"], 5)


class Learning(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("BOUNCER_")}
        self.env.update(HOME=home.name, USERPROFILE=home.name, BOUNCER_MIN_MB="1",
                        BOUNCER_WAIT="2")
        self.path = self.home / ".bouncer" / "queue.db"

    def invoke(self, *flags, code=0, arg="sensitive-test-argument", **env):
        script = Path(__file__).resolve().parents[1] / "bouncer.py"
        cmd = [sys.executable, str(script), "--verbose", *flags, sys.executable,
               "-c", "import time,os; x=bytearray(20000000); time.sleep(.45); "
               "raise SystemExit(int(os.getenv('RESULT','0')))", arg]
        p = subprocess.run(cmd, env=dict(self.env, RESULT=str(code), **env),
                           cwd=self.home, text=True, capture_output=True, timeout=12)
        self.assertEqual(p.returncode, code, p.stderr)
        return p.stderr

    def test_opt_out(self):
        self.assertIn("learning disabled", self.invoke("--no-learn"))
        db = sqlite3.connect(self.path)
        self.addCleanup(db.close)
        self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='samples'").fetchone())

    def test_reuse_privacy_failure_and_override(self):
        for i in range(3):
            self.assertIn(f"{i} matching runs", self.invoke())
        text = self.invoke(code=3)
        self.assertIn("3 matching runs", text)
        self.assertIn("CPU cores", text)
        self.assertIn("excluded", text)
        self.invoke("--no-learn")
        text = self.invoke(BOUNCER_PEAK_MB="64")
        self.assertIn("3 matching runs", text)
        self.assertIn("64 MiB (override)", text)
        self.assertIn("0 matching runs", self.invoke(arg="different"))
        (self.home / "source.c").write_bytes(b"x" * 16384)
        self.assertIn("0 matching runs", self.invoke())
        self.assertNotIn(b"sensitive-test-argument", self.path.read_bytes())
        db = sqlite3.connect(self.path)
        self.addCleanup(db.close)
        db.execute("UPDATE samples SET measured=0")
        db.commit()
        self.assertIn("0 matching runs", self.invoke())
        self.assertEqual(db.execute("SELECT count(*) FROM samples").fetchone()[0], 1)
