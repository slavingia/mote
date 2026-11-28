# Using mote from an app

An app brings three things and no more:

```
myapp/
  home/                 # soul (SOUL.md), skills/ (one SKILL.md per skill), calendar/ (one .md per event), config.json
  agent/adapter.py      # ~120 lines, copied from here: this file is the whole integration
  ...the app's own code
```

`adapter.py` spawns `mote --json` with `MOTE_HOME` pointing at `home/`, writes one
`{"type": "prompt", "text": ...}` line, and reads events until a `state` patch says `idle`. The text, the
reason it stopped and the usage come back together. There is no import of `mote` anywhere in the app —
the dependency is the protocol in the README section "For a client", which is why mote can shrink or be
rewritten underneath an app without touching it.

The same contract works from a language other than Python: it is one JSON line in and JSON lines out, so
a TypeScript or Go app needs its own ~40-line reader and nothing else.

## Why the adapter is a copy and not a package

mote's budget (2,700 lines, enforced in CI) covers `mote/` only. An adapter that lived inside mote would
be mote growing for each app's convenience. A copy that an app owns keeps the harness fixed and makes the
app's needs visible in the app's own diff. `tests/test_adapter.py` keeps this copy honest by driving it
against a scripted `mote` and asserting the protocol handling — so the day the protocol changes, this
example fails first.

## Rules the adapter follows, and an app should not break

- **One process per conversation**, `--session <id>` to continue one. mote keeps the transcript; the app
  keeps the id.
- **A turn ends at `state: idle`**, which carries `stop`, `usage` and `context`. Do not infer the end from
  text arriving.
- **Text is streamed** (`type: text`) and must be shown as it arrives; tool output never arrives here — it
  is in the transcript, `sessions/<id>.jsonl`.
- **`stop`** interrupts the running turn, including a shell command that is waiting.
- **The home is created by mote** on first run (soul, config, empty calendar), so an app only needs a
  writable directory.

## Reference: upstate

`antiwork/upstate` is the first app on this shape: `home/` holds two skills and two calendar events (a
weekly index refresh and a monthly shortlist), the cron calls `mote calendar run`, and the app's own code
knows nothing about models. That is the pattern to copy.
