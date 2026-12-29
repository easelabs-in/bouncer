#!/usr/bin/env python3
"""bouncer: queue big jobs so they don't overload the computer.

Usage: bouncer [--verbose] [--no-learn] [--] <command> [args...]
       bouncer --info     show the limits picked for this computer

--no-learn skips history and measurement. --verbose shows estimates and results.

Settings (environment variables):
  BOUNCER_SLOTS    jobs allowed to run at once
  BOUNCER_CORES    CPU cores per job (enforced on Linux only)
  BOUNCER_MIN_MB   free memory needed to start a job
  BOUNCER_PEAK_MB  estimated peak RAM per job
  BOUNCER_WAIT     seconds to wait in line before giving up (exit 75)
"""
import os, shutil, signal, subprocess, sys, time

import psutil
from bouncer_queue import schedule
from bouncer_history import Monitor

WIN = os.name == "nt"


def settings():
    cpus = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else list(range(os.cpu_count() or 1))
    total = psutil.virtual_memory().total >> 20
    env = lambda k, d: int(os.environ.get(k) or d)
    config = dict(
        cpus=cpus,
        slots=env("BOUNCER_SLOTS", max(1, min(len(cpus) // 4, round(total / 1024) // 6))),
        cores=max(1, min(len(cpus), env("BOUNCER_CORES", len(cpus) * 2 // 3))),
        min_mb=env("BOUNCER_MIN_MB", min(4096, max(1024, total // 5))),
        peak_mb=env("BOUNCER_PEAK_MB", min(1024, total // 10)),
        wait=env("BOUNCER_WAIT", 1800),
        total_mb=total)

    if config["slots"] < 1 or min(config["min_mb"], config["peak_mb"], config["wait"]) < 0:
        raise ValueError("slots must be positive and memory and wait must be nonnegative")
    return config


def run(cmd, c, slot, started):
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
    start = time.monotonic()
    job = subprocess.Popen([exe, *cmd[1:]], **kw)
    # Ctrl-C in a terminal already reaches the job; sending it twice can force-kill some tools.
    signal.signal(signal.SIGINT, signal.SIG_IGN if WIN or sys.stdin.isatty()
                  else lambda n, _: job.send_signal(n))
    if not WIN:
        for s in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(s, lambda n, _: job.send_signal(n))
    started(job.pid)
    rc = Monitor().wait(job, start, c) if c["learn"] else job.wait()
    return 128 - rc if rc < 0 else rc

def main(cmd=None):
    try:
        return admit(sys.argv[1:] if cmd is None else cmd)
    except KeyboardInterrupt:
        return 130

def admit(cmd):
    learn, verbose = True, False
    while cmd and cmd[0] in ("--verbose", "--no-learn", "--"):
        flag, cmd = cmd[0], cmd[1:]
        if flag == "--":
            break
        if flag == "--verbose":
            verbose = True
        else:
            learn = False
    if not cmd or cmd[0] in ("-h", "--help"):
        print(__doc__, file=sys.stderr); return 0 if cmd else 2
    try:
        c = settings()
    except ValueError as e:
        print(f"bouncer: bad setting: {e}", file=sys.stderr); return 2
    if cmd == ["--info"]:
        print({**c, "cpus": len(c["cpus"]), "free_mb": psutil.virtual_memory().available >> 20}); return 0
    if os.environ.get("BOUNCER_HELD"):
        exe = shutil.which(cmd[0])
        if not exe:
            print(f"bouncer: command not found: {cmd[0]}", file=sys.stderr); return 127
        rc = subprocess.call([exe, *cmd[1:]])
        return 128 - rc if rc < 0 else rc
    c.update(learn=learn, verbose=verbose, command=cmd)
    return schedule(c, lambda slot, started: run(cmd, c, slot, started))


if __name__ == "__main__":
    sys.exit(main())
