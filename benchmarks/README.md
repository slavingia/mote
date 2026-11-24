# Benchmarks

A side-by-side runner for mote against another agent on the same task,
in identical throwaway clones, with network and writes outside the bench
folder blocked.

## Shape

- `run.py` — runs one or more tasks on each agent, writes a JSON result,
  a unified diff and a trimmed log per `(task, agent)` pair under
  `results/`.
- `tasks.py` — the task list. The sample has one Q&A and two code tasks;
  edit it to point at your own repos and requests.
- `grade_packets.py` — builds blind grading packets from the results,
  with agent names stripped from paths. Point your grader at
  `results/grading/<task>.md` and keep `KEY.json` secret until it is done.
- `env.sh` — shared environment: no GitHub token, no SSH, a scratch
  `TMPDIR`, and private homes for both agents.
- `sandbox.sb` — a `sandbox-exec` profile that refuses writes outside
  the bench folder and a few caches.

## How it was used

The README table in the repo root came from six requests run once each
on Hermes and on mote with this harness, on 2026-11-23. The real tasks
and the results live outside the repo; this directory is the general
runner. Open issues #30–#37 track the measurement follow-ups: more
runs per task, smaller skills, blind grading, and so on.

## Run

    bash env.sh   # review and source
    python run.py             # all tasks, both agents
    python run.py pinch       # one task
    AGENTS=mote python run.py # one agent
    python grade_packets.py   # builds results/grading/

Each agent is launched under `sandbox-exec -f sandbox.sb`. The code task
prompt tells the agent it is in a throwaway clone and that pushing,
GitHub and messaging are disabled; the sandbox enforces it.

## What the harness does not do

- No grading: the blind packets are the output; the grader is your own.
- No install of either agent. `run.py` calls `mote` and `hermes` from
  `PATH`; set them up first.
- No per-task retry or statistics. One run is one row. #30 tracks the
  three-runs-per-task change.
