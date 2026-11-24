# Benchmarks

Run the same request on mote and on Hermes, each in its own throwaway clone, then grade the
two results without names and print a table.

## Run it

    python benchmarks/run.py --runs 3    # every task, both agents, three runs each
    python benchmarks/grade.py           # blind packets, scored 1 to 5 by a model
    python benchmarks/report.py          # the table, with the spread of the runs

Other forms:

    python benchmarks/run.py slug             # one task
    AGENTS=mote python benchmarks/run.py      # one agent
    EFFORT=low python benchmarks/run.py       # the same effort for both agents
    TASKS=benchmarks/gumroad.py python benchmarks/run.py --runs 3   # real Gumroad tasks
    PROVIDER=openai MODEL=<model> python benchmarks/run.py   # another provider and model, for both agents
    TASKS=~/private/tasks.py python benchmarks/run.py   # your own tasks

## What it needs

- macOS (`sandbox-exec`), and Python 3.10 or later. mote runs from this checkout; nothing is installed.
- `hermes` on `PATH` (or `HERMES=/path/to/hermes`), signed in, with its gateway running.
  `HERMES_HOME` names its home (default `~/.hermes`).
- Model access for mote. The first run makes `benchmarks/mote-home` and copies the soul, the
  memory and every skill of the Hermes home into it, so both agents start from the same
  knowledge. It copies `~/.mote/config.json` if there is one. If not, set `provider`, `model`
  and (for Vertex) `vertex_project` in `benchmarks/mote-home/config.json`, or set
  `ANTHROPIC_API_KEY`.

## The tasks

- `tasks.py`: three sample tasks that need no other repo: an answer from the prompt alone, an
  answer from a small repo, and a small fix with a test that fails before it. The runner
  builds that repo. Use it to check the setup.
- `gumroad.py`: eight real tasks from Gumroad, which is open source. Six are pull requests
  that were merged into antiwork/gumroad, from a 6-line accessibility fix to a new MCP tool
  across five files. The agent gets the repo as it was just before the merge and the problem
  in a user's words. The grader also sees what was really merged. Two are questions that
  the repo answers. The first run clones the repo once.
- Your own: a file in the same shape, named in `TASKS`. A task names a `repo` (a folder or a
  URL), a `base` commit or a `before` time, and for the grader a `reference` (the commit that
  fixed it, or the answer).

The six requests of the table in the main README are from a private repo and are not here.

## What each file does

- `run.py`: clones the repo as it was (`before`), starts both agents at the same time under
  the sandbox, and writes `results/<task>-<agent>-<run>.json`, `.diff` and `.log`.
- `sandbox.sb`: no writes outside this folder, the Hermes home and a few caches. The
  environment has no GitHub token, no git credentials and no SSH.
- `grade.py`: the two submissions become A and B in a random order, with agent names and
  folders removed. The grader is the model in `mote-home/config.json`, or `GRADER=<model>`.
  `--packets` builds the packets only.
- `report.py`: one row per task and agent, with mean, lowest and highest. For mote it also
  says how long it waited for the model and what the reflection turn cost.

## The permission rules on real commands

    python benchmarks/commands.py ~/.claude/projects ~/.mote/sessions

It takes every distinct shell command from the transcripts under those folders and asks the
default owner rules about each. Nothing is run. It prints the count of each verdict, every
command that made the checker raise, and the allowed commands that hold a risky word.

## How the numbers are taken

- **Answer:** the last message of the agent with no tool call, read from its session store.
  It is not the console output, which can hold diffs and tool previews.
- **Tokens sent:** input, cache read and cache write, summed over every request. For Hermes
  this includes the sessions it started. The calls it makes to a helper model for
  compression are not in its session totals, so its numbers are a lower bound.
- **Both agents run with `--yolo`.** The sandbox is the guard, not the permission rules.

## Limits

- Each agent is started by its own command line, so start-up time is in the seconds.
- The grader sees a diff, not a running app.
- One grader, one score per pair. Different graders can disagree by a point.
