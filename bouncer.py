#!/usr/bin/env python3
"""bouncer: queue big jobs so they don't overload the computer.

Usage: bouncer <command> [args...]
       bouncer --info     show the limits picked for this computer

Settings (environment variables):
  BOUNCER_SLOTS    jobs allowed to run at once
  BOUNCER_CORES    CPU cores per job (enforced on Linux only)
  BOUNCER_MIN_MB   free memory needed to start a job
  BOUNCER_WAIT     seconds to wait in line before giving up (exit 75)
"""
import os, shutil, signal, subprocess, sys, time

WIN, MAC = os.name == "nt", sys.platform == "darwin"

def memory_mb():
    """(total, available) in MB."""
    if WIN:
        import ctypes
        class S(ctypes.Structure):
            _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (n, ctypes.c_ulonglong) for n in ("total", "avail", "a", "b", "c", "d", "e")]
        s = S(); s.len = ctypes.sizeof(S)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
        return s.total >> 20, s.avail >> 20
    if MAC:
        total = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"]))
        lines = subprocess.check_output(["vm_stat"], text=True).splitlines()
        page = int(lines[0].split("page size of")[1].split()[0])
        pages = {k: int(v.strip(" .")) for k, v in (l.split(":") for l in lines[1:])}
        free = sum(pages.get("Pages " + k, 0) for k in ("free", "inactive", "speculative"))
        return total >> 20, (free * page) >> 20
    m = {l.split(":")[0]: int(l.split()[1]) for l in open("/proc/meminfo")}
    return m["MemTotal"] // 1024, m["MemAvailable"] // 1024

def settings():
    cpus = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else list(range(os.cpu_count() or 1))
    total = memory_mb()[0]
    env = lambda k, d: int(os.environ.get(k) or d)
    return dict(
        cpus=cpus,
        slots=env("BOUNCER_SLOTS", max(1, min(len(cpus) // 4, round(total / 1024) // 6))),
        cores=max(1, min(len(cpus), env("BOUNCER_CORES", len(cpus) * 2 // 3))),
        min_mb=env("BOUNCER_MIN_MB", min(4096, max(1024, total // 5))),
        wait=env("BOUNCER_WAIT", 1800),
        total_mb=total)

def try_lock(path):
    f = open(path, "a+")          # not inherited by the job
    try:
        if WIN:
            import msvcrt
            f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()

def run(cmd, c, slot):
    exe = shutil.which(cmd[0])
    if not exe:
        print(f"bouncer: command not found: {cmd[0]}", file=sys.stderr); return 127
    kw = {"env": {**os.environ, "BOUNCER_HELD": "1"}}
    if WIN:
        kw["creationflags"] = subprocess.BELOW_NORMAL_PRIORITY_CLASS
    else:
        def limit():
            os.nice(5)
            if hasattr(os, "sched_setaffinity"):   # Linux only
                cpus, n = c["cpus"], c["cores"]
                at = slot * (len(cpus) - n) // max(1, c["slots"] - 1)
                os.sched_setaffinity(0, cpus[at:at + n])
        kw["preexec_fn"] = limit
    job = subprocess.Popen([exe, *cmd[1:]], **kw)
    # Ctrl-C in a terminal already reaches the job; sending it twice can force-kill some tools.
    signal.signal(signal.SIGINT, signal.SIG_IGN if WIN or sys.stdin.isatty()
                  else lambda n, _: job.send_signal(n))
    if not WIN:
        for s in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(s, lambda n, _: job.send_signal(n))
    rc = job.wait()
    return 128 - rc if rc < 0 else rc

def main(cmd=None):
    try:
        return admit(sys.argv[1:] if cmd is None else cmd)
    except KeyboardInterrupt:
        return 130

def admit(cmd):
    if not cmd or cmd[0] in ("-h", "--help"):
        print(__doc__, file=sys.stderr); return 0 if cmd else 2
    try:
        c = settings()
    except ValueError as e:
        print(f"bouncer: bad setting: {e}", file=sys.stderr); return 2
    if cmd == ["--info"]:
        print({**c, "cpus": len(c["cpus"]), "free_mb": memory_mb()[1]}); return 0
    if os.environ.get("BOUNCER_HELD"):
        exe = shutil.which(cmd[0])
        if not exe:
            print(f"bouncer: command not found: {cmd[0]}", file=sys.stderr); return 127
        rc = subprocess.call([exe, *cmd[1:]])
        return 128 - rc if rc < 0 else rc
    # Under the home folder, not the temp folder: tools that change TMPDIR must share one queue.
    d = os.path.join(os.path.expanduser("~"), ".bouncer"); os.makedirs(d, mode=0o700, exist_ok=True)
    end, said = time.monotonic() + c["wait"], False
    while True:
        why = f"{c['slots']} jobs already running"
        for i in range(c["slots"]):
            lock = try_lock(os.path.join(d, f"slot{i}"))
            if not lock: continue
            free = memory_mb()[1]
            if free >= c["min_mb"]:
                return run(cmd, c, i)
            why = f"only {free} MB free, needs {c['min_mb']}"
            lock.close(); break
        if not said:
            print(f"bouncer: waiting, {why}", file=sys.stderr); said = True
        if time.monotonic() >= end:
            print(f"bouncer: gave up waiting ({why}). Nothing ran.", file=sys.stderr); return 75
        time.sleep(1)

if __name__ == "__main__":
    sys.exit(main())
