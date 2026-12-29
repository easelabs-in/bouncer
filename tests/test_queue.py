import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bouncer_queue as queue


class Policy(unittest.TestCase):
    @patch("bouncer_queue.pressure", return_value=False)
    @patch("bouncer_queue.growth", return_value=500)
    def test_reservation(self, growth, pressure):
        head = dict(floor=100, peak=400)
        self.assertIn("500 MB reserved", queue.blocked(head, [{}], 999, 5000))
        self.assertIsNone(queue.blocked(head, [{}], 1000, 5000))

    @patch("bouncer_queue.psutil.Process")
    def test_only_unspent_memory_is_reserved(self, process):
        child = process.return_value.children.return_value = [unittest.mock.Mock()]
        child[0].memory_info.return_value.rss = 200 << 20
        self.assertEqual(queue.growth(dict(pid=1, peak=300)), 100)
        self.assertEqual(queue.growth(dict(pid=1, peak=100)), 0)

    @patch("bouncer_queue.pressure", return_value=True)
    def test_pressure(self, pressure):
        self.assertIn("pressure", queue.blocked({}, [], 900, 1000))


class Handoff(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("BOUNCER_")}
        self.env.update(HOME=home.name, USERPROFILE=home.name, BOUNCER_SLOTS="1",
                        BOUNCER_MIN_MB="1", BOUNCER_PEAK_MB="0", BOUNCER_WAIT="12")

    def start(self, **overrides):
        script = Path(__file__).resolve().parents[1] / "bouncer.py"
        p = subprocess.Popen([sys.executable, str(script), sys.executable, "-c",
                              "print('running', flush=True); input()"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, env={**self.env, **overrides})
        self.addCleanup(self.finish, p)
        return p

    def finish(self, p):
        if p.stdin.closed:
            return
        p.communicate("\n", timeout=15)

    def test_fifo_and_cancel(self):
        a = self.start()
        self.assertEqual(a.stdout.readline().strip(), "running")
        b = self.start()
        self.assertIn("slots occupied", b.stdout.readline())
        c = self.start()
        self.assertIn("earlier job", c.stdout.readline())
        d = self.start()
        self.assertIn("earlier job", d.stdout.readline())
        c.kill()
        c.wait(timeout=5)
        self.finish(a)
        self.assertEqual(b.stdout.readline().strip(), "running")
        self.assertIn("slots occupied", d.stdout.readline())
        self.finish(b)
        self.assertEqual(d.stdout.readline().strip(), "running")

    def test_memory_blocked_head_times_out(self):
        a = self.start(BOUNCER_MIN_MB="999999999", BOUNCER_WAIT="2")
        self.assertIn("waiting", a.stdout.readline())
        b = self.start()
        self.assertIn("earlier job", b.stdout.readline())
        self.assertEqual(a.wait(timeout=6), 75)
        self.assertEqual(b.stdout.readline().strip(), "running")

    def test_wrapper_crash_preserves_running_child(self):
        a = self.start()
        self.assertEqual(a.stdout.readline().strip(), "running")
        b = self.start()
        self.assertIn("slots occupied", b.stdout.readline())
        a.kill()
        a.wait(timeout=5)
        c = self.start(BOUNCER_WAIT="0")
        self.assertEqual(c.wait(timeout=5), 75)
        self.finish(a)
        self.assertEqual(b.stdout.readline().strip(), "running")
