# How scheduling works

Each user has one queue across projects. Jobs wait for both a slot and enough
memory. Bouncer checks the host’s RAM, so a container may have less available.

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

Suppose 8 GiB is available. A running build uses 1 GiB and may reach 6 GiB.
Bouncer sets aside the remaining 5 GiB of expected growth. That leaves 3 GiB
for the next job and the memory reserved for other apps.

Before admitting a job, Bouncer subtracts expected growth of running jobs
from available RAM. Each job reserves its estimated peak minus memory already
used by its process tree, with a minimum of zero. The remaining RAM must
cover the new estimate plus `BOUNCER_MIN_MB`. Estimates are recorded before
launch. They cannot enforce a hard limit. Shared memory may be counted twice
when measuring processes.

Admissions pause below 5% available RAM. On Linux they also pause when
all runnable tasks stalled on memory for at least 1% of the last 10 seconds
as measured by the kernel's pressure average.

See [settings](usage.md#settings) to change the memory budget or timeout.
