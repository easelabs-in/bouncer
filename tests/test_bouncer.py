import os, subprocess, sys, tempfile, time, unittest

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "bouncer.py")
PY = sys.executable

class Bouncer(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("BOUNCER_")}
        self.env.update(HOME=home.name, USERPROFILE=home.name,
                        BOUNCER_SLOTS="1", BOUNCER_MIN_MB="1", BOUNCER_PEAK_MB="0", BOUNCER_WAIT="1")

    def run_it(self, *args, **env):
        return subprocess.run([PY, SCRIPT, *args], env={**self.env, **env},
                              capture_output=True, text=True, timeout=60)

    def test_exit_code_is_the_jobs(self):
        self.assertEqual(self.run_it(PY, "-c", "raise SystemExit(3)").returncode, 3)

    def test_unknown_command(self):
        self.assertEqual(self.run_it("no-such-command-xyz").returncode, 127)

    def test_bad_setting(self):
        self.assertEqual(self.run_it("--info", BOUNCER_SLOTS="two").returncode, 2)

    def test_nested_call_does_not_wait_for_itself(self):
        self.assertEqual(self.run_it(PY, SCRIPT, PY, "-c", "pass").returncode, 0)

    def test_full_queue_gives_up(self):
        first = subprocess.Popen(
            [PY, SCRIPT, PY, "-c", "import time; print('up', flush=True); time.sleep(8)"],
            env=self.env, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(first.stdout.readline().strip(), "up")
            second = self.run_it(PY, "-c", "print('ran')")
            self.assertEqual((second.returncode, second.stdout), (75, ""))
        finally:
            first.communicate()
        self.assertEqual(self.run_it(PY, "-c", "pass").returncode, 0)

if __name__ == "__main__":
    unittest.main()
