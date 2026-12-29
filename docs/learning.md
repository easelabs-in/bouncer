# Learning and privacy

```sh
bouncer --verbose npm test
bouncer --no-learn npm test
```

Learning is on by default. Put flags before the command. Verbose mode prints
the RAM reservation, matching run count, predicted duration and average CPU
cores when available, then the measured results. Only the RAM prediction affects when a job starts.
CPU and time are medians of up to nine recent successes. Queue time is excluded.
Use `--no-learn` to skip history lookup, sampling and recording for one run.
Queue coordination and live safety checks still apply.

## What stays on your computer

A local fingerprint groups runs by working directory, exact arguments,
executable metadata, CPU allocation, selected worker settings, common manifest
and lockfile metadata, cache markers and approximate source size. Bouncer checks
up to 128 entries each in the working directory, src, lib, app and tests.
It also checks sizes of likely file arguments. Deep edits, tools hidden behind
wrappers and cache contents can escape detection. Bouncer stores the fingerprint, its key and measurements in
`~/.bouncer/queue.db`. It omits raw arguments and paths. Anyone with the
database could test guesses against the key. Use `--no-learn` for sensitive jobs.

## How Bouncer estimates peak RAM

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
