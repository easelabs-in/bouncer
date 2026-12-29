# Bouncer

Bouncer queues builds, tests and installs across projects so your PC stays responsive.

https://github.com/user-attachments/assets/a53134b1-1a52-4c30-a49c-e14881ecbd4c

[Full video with sound (1:24)](https://github.com/easelabs-in/bouncer/raw/refs/heads/main/docs/Bouncer.mp4) · [Captions](docs/Bouncer.srt)

## Get started

You need Python 3.9+, Git and [pipx](https://pipx.pypa.io).

```sh
pipx install git+https://github.com/easelabs-in/bouncer.git
bouncer --info
```

Put `bouncer` before any demanding command.

```sh
bouncer npm test
```

Bouncer picks limits from your CPU and RAM. Jobs start in order at lower priority.
Only commands launched through Bouncer share the queue.

Learning stays local. Use `--verbose` to see predictions or `--no-learn` to skip learning for one run.

[Settings and AI agents](docs/usage.md) · [How scheduling works](docs/scheduling.md) · [Learning and privacy](docs/learning.md) · [MIT license](LICENSE)
