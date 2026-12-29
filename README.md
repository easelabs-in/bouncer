# bouncer

Lets only so many heavy jobs in at once.

[Watch how Bouncer works (83 seconds)](docs/Bouncer.mp4) · [Download captions](docs/Bouncer.srt)

Put it in front of a test suite, typecheck, install or image build:

    bouncer npm test

Other jobs wait in line, so your computer stays usable, even with several projects or AI agents running.

## Install

Needs Python 3.9+ and [pipx](https://pipx.pypa.io). From a clone of this repo:

    pipx install .

## What it does

- Picks limits from your cores and memory. See them with `bouncer --info`.
- Starts a job only when a slot and enough memory are free.
- Runs it at lower priority. On Linux, also limits which cores it uses.
- Returns the job's exit code. Exit 75 means it gave up waiting and ran nothing.

| | Linux | macOS | Windows |
|---|---|---|---|
| Queue and memory check | yes | yes | yes |
| Lower priority | yes | yes | yes |
| Core limit | yes | no | no |

The queue is per user. It reads the computer's memory, not a container's limit.

## Settings

| Variable | Meaning |
|---|---|
| `BOUNCER_SLOTS` | jobs at once |
| `BOUNCER_CORES` | cores per job (Linux) |
| `BOUNCER_MIN_MB` | free memory needed to start |
| `BOUNCER_PEAK_MB` | estimated peak memory for this command |
| `BOUNCER_WAIT` | seconds to wait, default 1800 |

## For AI agents

Add to your `CLAUDE.md` or `AGENTS.md`:

    Run test suites, full typechecks, installs and image builds as `bouncer <command>`.

## Learning

    bouncer --verbose npm test
    bouncer --no-learn npm test

Learning is on by default. Put flags before the command. Verbose mode prints
the RAM reservation, matching run count, predicted duration and average CPU
cores when available, then the measured results. Only RAM changes admission.
CPU and time are medians of up to nine recent successes. Queue time is excluded.
Use `--no-learn` to skip history lookup, sampling and recording for one run.
Queue coordination and live safety checks still apply.

A local keyed digest groups runs by working directory, exact arguments,
executable metadata, CPU allocation, selected worker settings, common manifest
and lockfile metadata, cache markers and approximate source size. Bouncer checks
up to 128 entries each in the working directory, src, lib, app and tests.
It also checks sizes of likely file arguments. Deep edits, tools hidden behind
wrappers and cache contents can escape detection. The database holds the key,
digests and measurements. It omits raw arguments and paths. Anyone with the
database could test guesses against the key. Use `--no-learn` for sensitive jobs.

- The first three reliable runs keep the default floor. Larger observed peaks
  can raise it immediately.
- With 3–5 successes the estimate adds 30% to the highest measured peak.
  With 6–19 it adds 20%.
- With 20 or more it uses the larger of the recent six-run maximum and the
  95th percentile, plus 10% and a correction for recent underestimates.
- A missed peak triggers extra headroom. Failed or poorly sampled runs can
  raise a reservation but do not train the CPU or duration estimates.
- Confidence describes RAM sample count and variation. It is a heuristic.
  History retains up to 48 records per context. Learning runs prune records
  older than 90 days.

Sampling starts frequently and slows down for long jobs. Short spikes and
brief child processes can be missed. If a reservation is too large for the
machine, set `BOUNCER_PEAK_MB` to override it. An override still allows learning.

## How the queue works

The oldest waiting command coordinates admission. A later job cannot skip a
job waiting for memory. The deadline covers queue time, not command runtime.
Bouncer prints the reason when it changes.

SQLite stores tickets and process details in `~/.bouncer/queue.db`. It stores
no command arguments. Local TCP connections carry wakeups only. Waiting jobs
sleep until the job ahead starts or leaves. The first waiter watches running
jobs and checks RAM only when a slot is available. If memory blocks admission,
it checks again after 1, 2, 4, then 8 seconds until something changes.
A surviving child of a crashed wrapper also requires timed checks.
No service stays running when the queue empties.

## Memory budget

The initial peak estimate is 10% of total RAM, capped at 1024 MiB. Set
`BOUNCER_PEAK_MB` per command if you know its likely peak. Set it to zero
to disable that job's reservation. For example, on Linux or macOS:

    BOUNCER_PEAK_MB=2048 bouncer npm test

Before admitting a job, Bouncer subtracts expected growth of running jobs
from available RAM. Each job reserves its estimated peak minus memory already
used by its process tree, with a minimum of zero. The remaining RAM must
cover the new estimate plus `BOUNCER_MIN_MB`. Estimates are recorded before
launch. They cannot enforce a hard limit. Shared memory may be counted twice
when measuring processes.

Admissions pause below 5% available RAM. On Linux they also pause when
all runnable tasks stalled on memory for at least 1% of the last 10 seconds
as measured by the kernel's pressure average.

## Test

    python -m pip install .
    python -m unittest discover tests

This installs psutil for process and memory readings. Stop older versions
before upgrading. The previous file locks and the new queue are independent.
