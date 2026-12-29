# bouncer

Lets only so many heavy jobs in at once.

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
| `BOUNCER_WAIT` | seconds to wait, default 1800 |

## For AI agents

Add to your `CLAUDE.md` or `AGENTS.md`:

    Run test suites, full typechecks, installs and image builds as `bouncer <command>`.

## Test

    python -m unittest discover tests
