"""Local, bounded forecasts and process-tree measurements."""
import hmac
import itertools
import json
import math
import os
from pathlib import Path
import shutil
import statistics
import sys
import threading
import time

import psutil

TTL = 90 * 86400
MANIFESTS = ("Makefile", "package.json", "pnpm-lock.yaml", "package-lock.json",
             "yarn.lock", "pyproject.toml", "uv.lock", "requirements.txt", "Cargo.lock",
             "go.sum", "tsconfig.json", "CMakeLists.txt", "pom.xml")
EXTENSIONS = {".c", ".cpp", ".h", ".py", ".ts", ".tsx", ".js", ".jsx", ".rs",
              ".java", ".go", ".swift", ".kt", ".vue"}


def fingerprint(secret, cmd, config):
    """Bound filesystem work. Never execute the tool or persist its arguments."""
    def stamp(path):
        try:
            info = os.stat(path)
            return info.st_size, info.st_mtime_ns
        except (OSError, ValueError):
            return None

    exe = shutil.which(cmd[0]) or cmd[0]
    workers = ("MAKEFLAGS", "CARGO_BUILD_JOBS", "GOMAXPROCS", "OMP_NUM_THREADS",
               "PYTEST_XDIST_AUTO_NUM_WORKERS", "NODE_OPTIONS", "CI")
    data = [os.getcwd(), cmd, exe, stamp(exe), config["cores"], len(config["cpus"]),
            [os.getenv(k) for k in workers], [stamp(p) for p in MANIFESTS],
            [os.path.exists(p) for p in ("node_modules/.cache", ".next/cache",
                                         "target", ".pytest_cache", "build", "dist")]]
    # Avoid walking dependency directories or entire repositories.
    for directory in (".", "src", "lib", "tests", "app"):
        sizes = []
        try:
            with os.scandir(directory) as entries:
                for item in itertools.islice(entries, 128):
                    if Path(item.name).suffix in EXTENSIONS:
                        sizes.append(item.stat(follow_symlinks=False).st_size)
        except OSError:
            pass
        data.append((len(sizes).bit_length(), sum(sizes).bit_length()))
    for arg in cmd[1:33]:
        if not arg.startswith("-") and len(arg) < 512 and Path(arg).suffix:
            info = stamp(arg)
            data.append(info[0].bit_length() if info else None)
    return hmac.digest(secret, json.dumps(data).encode(), "sha256")


def forecast(rows, default):
    """Rows are newest first. Failed or incomplete measurements only raise RAM."""
    good = [r for r in rows if r["ok"]]
    n = len(good)
    result = dict(count=n, peak=default, confidence="low", cpu=None, seconds=None)
    if not rows:
        return result
    peaks = [r["mb"] for r in good]
    high = max((r["mb"] for r in good[:6]), default=0)
    failed = max((r["mb"] for r in rows if not r["ok"]), default=0)
    if n < 3:
        peak = max(default, max(r["mb"] for r in rows) * 1.3)
    elif n < 20:
        peak = max(high, max(peaks)) * (1.3 if n < 6 else 1.2)
    else:
        p95 = sorted(peaks)[math.ceil(.95 * n) - 1]
        errors = [max(0, r["mb"] - r["estimate"]) for r in good[:12]]
        peak = max(high, p95) * 1.1 + statistics.mean(errors)
    if n:
        recent = good[:9]
        result["seconds"] = statistics.median(r["seconds"] for r in recent)
        result["cpu"] = statistics.median(r["cpu"] for r in recent)
        if n >= 3 and max(peaks[:9]) <= 1.5 * min(peaks[:9]):
            result["confidence"] = "high" if n >= 20 else "medium"
    peak = max(peak, failed * 1.3)
    if good and good[0]["mb"] > good[0]["estimate"]:
        peak = max(peak, high * 1.3)
        result["confidence"] = "low"
    result["peak"] = math.ceil(peak)
    return result


def prepare(db, cmd, c):
    db.execute("CREATE TABLE IF NOT EXISTS info(id INTEGER PRIMARY KEY, secret BLOB)")
    db.execute("INSERT OR IGNORE INTO info VALUES(1, randomblob(32))")
    db.execute("""CREATE TABLE IF NOT EXISTS samples(
        context BLOB, measured REAL, mb INTEGER, seconds REAL, cpu REAL,
        estimate INTEGER, ok INTEGER)""")
    db.execute("CREATE INDEX IF NOT EXISTS by_context ON samples(context, measured)")
    db.execute("DELETE FROM samples WHERE measured < ?", (time.time() - TTL,))
    secret = db.execute("SELECT secret FROM info WHERE id=1").fetchone()[0]
    c["context"] = fingerprint(secret, cmd, c)
    c["default"] = c["peak_mb"]


def refresh(db, c):
    rows = db.execute("""SELECT * FROM samples WHERE context=?
        ORDER BY measured DESC LIMIT 48""", (c["context"],)).fetchall()
    prediction = forecast(rows, c["default"])
    if not os.getenv("BOUNCER_PEAK_MB"):
        c["peak_mb"] = prediction["peak"]
    if c["verbose"] and prediction != c.get("prediction"):
        details = ""
        if prediction["count"]:
            details = f", {prediction['seconds']:.2f}s, {prediction['cpu']:.2f} CPU cores"
        source = "override" if os.getenv("BOUNCER_PEAK_MB") else prediction["confidence"]
        print(f"bouncer: reserving {c['peak_mb']} MiB ({source}), "
              f"{prediction['count']} matching runs{details}", file=sys.stderr)
    c["prediction"] = prediction


class Monitor:
    def __init__(self):
        self.peak = self.samples = 0
        self.cpu = {}
        self.complete = True
        self.stop = threading.Event()

    def sample(self, pid):
        try:
            root = psutil.Process(pid)
            interval = .025
            while not self.stop.is_set():
                tick = time.monotonic()
                rss = 0
                for proc in [root, *root.children(recursive=True)]:
                    try:
                        with proc.oneshot():
                            rss += proc.memory_info().rss
                            times = proc.cpu_times()
                            self.cpu[proc.pid, proc.create_time()] = times.user + times.system
                    except psutil.NoSuchProcess:
                        continue
                if rss:
                    self.peak = max(self.peak, math.ceil(rss / 2**20))
                    self.samples += 1
                elapsed = time.monotonic() - tick
                # Capture short builds before backing off on hosts with many processes.
                self.stop.wait(interval if self.samples < 5 else max(interval, elapsed * 20))
                interval = min(.5, interval * 1.2)
        except psutil.NoSuchProcess:
            pass
        except (psutil.Error, OSError):
            self.complete = False

    def wait(self, job, start, c):
        # The CLI launches one job. On Unix include CPU from reaped descendants.
        if os.name == "posix":
            import resource
            before = resource.getrusage(resource.RUSAGE_CHILDREN)
        thread = threading.Thread(target=self.sample, args=(job.pid,), daemon=True)
        thread.start()
        try:
            rc = job.wait()
        finally:
            self.stop.set()
            thread.join()
        duration = max(.001, time.monotonic() - start)
        cpu = sum(self.cpu.values())
        if os.name == "posix":
            after = resource.getrusage(resource.RUSAGE_CHILDREN)
            cpu = max(cpu, after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime)
        cores = cpu / duration
        valid = rc == 0 and self.complete and self.samples >= 3
        if c["verbose"]:
            print(f"bouncer: observed {self.peak} MiB, {duration:.2f}s, {cores:.2f} CPU cores"
                  + ("" if valid else " (excluded from successful runs)"), file=sys.stderr)
        if valid or self.peak > c["peak_mb"]:
            c["measurement"] = (self.peak, duration, cores, c["peak_mb"], int(valid))
        return rc


def record(db, c):
    db.execute("INSERT INTO samples VALUES(?,?,?,?,?,?,?)",
               (c["context"], time.time(), *c["measurement"]))
    db.execute("""DELETE FROM samples WHERE rowid IN (
        SELECT rowid FROM samples WHERE context=? ORDER BY measured DESC LIMIT -1 OFFSET 48
    )""", (c["context"],))
