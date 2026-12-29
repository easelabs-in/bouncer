# Running Bouncer

On Linux, macOS and Windows, Bouncer queues commands and lowers their priority.
Only Linux also limits which CPU cores a job can use.

## Commands

```sh
bouncer --info
bouncer --verbose npm test
bouncer --no-learn npm test
```

Put Bouncer flags before the command. Flags after it go to the command.
`--info` shows the current limits and available memory.

Bouncer returns the command’s exit code. If Bouncer reports a queue timeout
and exits with 75, the command never started. A command can also return 75
itself, so check the message.

## AI agents

Add this line to your project’s `AGENTS.md` or `CLAUDE.md`.

> Run test suites, full typechecks, installs and image builds as `bouncer <command>`.

Use Bouncer in every terminal and agent that should share the queue.
A nested Bouncer command uses its parent’s slot.

## Settings

Set these environment variables to override the defaults. Memory values use
MiB, where 1 GiB equals 1024 MiB.

| Variable | Controls | Default |
|---|---|---|
| `BOUNCER_SLOTS` | Simultaneous jobs | One per 4 logical cores or 6 GiB of RAM, whichever allows fewer jobs. Minimum 1. |
| `BOUNCER_CORES` | Logical cores per job on Linux | Two thirds of available cores, rounded down. Minimum 1. |
| `BOUNCER_MIN_MB` | Memory to leave for other apps | 20% of total RAM, between 1024 and 4096 MiB |
| `BOUNCER_PEAK_MB` | Estimated peak RAM for this job | [Learned estimate](learning.md) or 10% of RAM, capped at 1024 MiB for a new job |
| `BOUNCER_WAIT` | Seconds to wait for a slot and memory | 1800. Use 0 to try once. |

For example, reserve 2 GiB for one test run on Linux or macOS.

```sh
BOUNCER_PEAK_MB=2048 bouncer npm test
```

Setting the peak to zero disables that job’s reservation. The other memory
checks still apply. Overriding the estimate leaves learning enabled.

## Install from a clone

Run `pipx install .` from the repository root. The installer adds `psutil`
for CPU and memory readings. Let jobs finish before upgrading from the old
file-lock version. It uses a separate queue.

## Run the tests

From the repository root in a Python virtual environment, run

```sh
python -m pip install .
python -m unittest discover tests
```
