"""The oldest waiter coordinates admission. SQLite serializes handoffs.

Each phase (waiting, running) has a local socket. Its closure wakes anyone
watching that phase, even if the wrapper crashes. No commands travel over it.
"""
import contextlib
import os
import select
import socket
import sqlite3
import sys
import threading
import time
from pathlib import Path

import psutil
import bouncer_history as history


def alive(pid, born):
    try:
        p = psutil.Process(pid)
        return p.create_time() == born and p.status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False
    except psutil.AccessDenied:
        return True


def growth(row):
    """Only reserve the part of the estimate not already in use."""
    try:
        children = psutil.Process(row["pid"]).children(recursive=True)
        used = sum(p.memory_info().rss for p in children) >> 20
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        used = 0
    return max(0, row["peak"] - used)


def pressure():
    # Linux PSI reports the percentage of time all runnable tasks stalled.
    try:
        with open("/proc/pressure/memory") as stats:
            for line in stats:
                if line.startswith("full "):
                    return float(line.split()[1].split("=")[1]) >= 1
    except OSError:
        pass
    return False


def blocked(head, running, available, total):
    if available < total // 20 or pressure():
        return "system memory pressure"
    reserved = sum(growth(job) for job in running)
    needed = head["floor"] + head["peak"]
    if available - reserved < needed:
        return f"{available} MB available, {reserved} MB reserved, need {needed} MB"
    return None


def listener():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    sock.setblocking(False)
    return sock


def accept_watch(server, peers):
    try:
        peer, _ = server.accept()
        peers.append(peer)
    except BlockingIOError:
        pass


def serve(server, stop):
    # Start only after Popen, so Unix preexec_fn runs before any threads.
    peers = []
    try:
        while True:
            ready = select.select([server, stop, *peers], [], [])[0]
            if stop in ready:
                return
            for sock in ready:
                if sock is server:
                    accept_watch(server, peers)
                else:
                    peers.remove(sock)
                    sock.close()
    finally:
        for peer in peers:
            peer.close()


@contextlib.contextmanager
def transaction(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        yield


def decide(db, ticket, c, port):
    rows = list(db.execute("SELECT * FROM jobs ORDER BY id"))
    lost = set()
    for row in rows[:]:
        if not alive(row["pid"], row["born"]):
            if row["child"] and alive(row["child"], row["child_born"]):
                lost.add(row["id"])
                continue
            db.execute("DELETE FROM jobs WHERE id=?", (row["id"],))
            rows.remove(row)
    running = [r for r in rows if r["slot"] is not None]
    waiting = [r for r in rows if r["slot"] is None]
    index = next(i for i, r in enumerate(waiting) if r["id"] == ticket)
    if index:
        return None, "earlier job in line", [waiting[index - 1]], False
    watched = [r for r in running if r["id"] not in lost]
    busy = {r["slot"] for r in running}
    limit = min([c["slots"]] + [r["capacity"] for r in running])
    if len(running) >= limit:
        return None, "all slots occupied", watched, bool(lost)
    if c["learn"]:
        history.refresh(db, c)
    mem = psutil.virtual_memory()
    reason = blocked(dict(floor=c["min_mb"], peak=c["peak_mb"]), running, mem.available >> 20, mem.total >> 20)
    if reason:
        return None, reason, watched, True
    slot = next(i for i in range(limit) if i not in busy)
    db.execute("UPDATE jobs SET slot=?, port=?, peak=? WHERE id=?",
               (slot, port, c["peak_mb"], ticket))
    return slot, None, [], False


def wait_for_change(db, server, peers, watched, timeout):
    with contextlib.ExitStack() as stack:
        links = []
        for row in watched:
            try:
                link = socket.create_connection(("127.0.0.1", row["port"]), timeout=1)
            except OSError:
                # The phase ended between the transaction and connect.
                return
            links.append(stack.enter_context(link))
        # A phase can end and its port can be reused before connect returns.
        # Validate after subscribing, so a stale connection cannot lose a wakeup.
        for row in watched:
            current = db.execute("SELECT port FROM jobs WHERE id=?", (row["id"],)).fetchone()
            if not current or current["port"] != row["port"] or not alive(row["pid"], row["born"]):
                return
        end = time.monotonic() + timeout
        while True:
            ready, _, errors = select.select([server, *links, *peers], [], links,
                                              max(0, end - time.monotonic()))
            if errors or not ready or any(s in ready for s in links):
                return
            for sock in ready:
                if sock is server:
                    accept_watch(server, peers)
                else:
                    peers.remove(sock)
                    sock.close()


def schedule(c, launch):
    directory = Path.home() / ".bouncer"
    directory.mkdir(mode=0o700, exist_ok=True)
    with contextlib.ExitStack() as stack:
        db = stack.enter_context(contextlib.closing(sqlite3.connect(directory / "queue.db")))
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, pid INTEGER, born REAL,
            port INTEGER, capacity INTEGER, floor INTEGER, peak INTEGER, slot INTEGER,
            child INTEGER, child_born REAL)""")
        if c["learn"]:
            with db:
                history.prepare(db, c["command"], c)
        elif c["verbose"]:
            print(f"bouncer: learning disabled, reserving {c['peak_mb']} MiB", file=sys.stderr)
        waiting = stack.enter_context(listener())
        active = stack.enter_context(listener())
        peers = []
        with transaction(db):
            ticket = db.execute("""INSERT INTO jobs(pid,born,port,capacity,floor,peak)
                VALUES(?,?,?,?,?,?)""", (os.getpid(), psutil.Process().create_time(),
                waiting.getsockname()[1], c["slots"], c["min_mb"], c["peak_mb"])).lastrowid
        try:
            deadline = time.monotonic() + c["wait"]
            delay, last = 1, None
            while True:
                with transaction(db):
                    if last and time.monotonic() >= deadline:
                        print("bouncer: timed out. Nothing ran.", file=sys.stderr)
                        return 75
                    slot, reason, watched, retry = decide(db, ticket, c, active.getsockname()[1])
                if slot is not None:
                    waiting.close()
                    for peer in peers:
                        peer.close()
                    def started(pid):
                        try:
                            born = psutil.Process(pid).create_time()
                        except psutil.NoSuchProcess:
                            return
                        with transaction(db):
                            db.execute("UPDATE jobs SET child=?, child_born=? WHERE id=?",
                                       (pid, born, ticket))
                        reader, writer = socket.socketpair()
                        stack.enter_context(reader)
                        thread = threading.Thread(target=serve, args=(active, reader), daemon=True)
                        thread.start()
                        stack.callback(thread.join)
                        stack.enter_context(writer)

                    return launch(slot, started)
                if reason != last:
                    print(f"bouncer: waiting, {reason}", file=sys.stderr, flush=True)
                    last = reason
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    wait_for_change(db, waiting, peers, watched,
                                    min(delay, remaining) if retry else remaining)
                    delay = min(8, delay * 2) if retry else 1
        finally:
            with transaction(db):
                db.execute("DELETE FROM jobs WHERE id=?", (ticket,))
                if "measurement" in c:
                    history.record(db, c)
            for peer in peers:
                peer.close()
