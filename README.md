# mote

A small single agent that is careful with tokens. One model, one loop, four tools,
and a home directory under git that holds everything it knows about itself.

About 2,600 lines of Python in 13 files. No dependencies: only the standard library.

## How it differs from Hermes

mote keeps the idea that makes [Hermes Agent](https://github.com/NousResearch/hermes-agent)
good, an agent that improves itself by rewriting its own skills, and drops most of the rest.

| | Hermes | mote |
|---|---|---|
| Size | Hundreds of files; the CLI alone is 16,000 lines | About 2,600 lines in 13 files |
| Tools in every request | Dozens of schemas (terminal, files, browser, vision, kanban, cron, delegation, ...) | Four: `bash`, `read`, `edit`, `mcp` |
| Fixed cost per request | About 28K tokens from the CLI, about 40K through the gateway | About 2.1K tokens; about 8K with 103 skills listed |
| Agents | Subagents and delegation | One agent, one conversation |
| MCP servers | Every tool schema loaded into the prompt | Server names only; tool lists and schemas fetched when needed |
| Skills | Loaded whole on every use, however large they have grown | Any length, read in pieces: at most 8,000 chars per read, with `mote recall` to find the section |
| Self-improvement | Skill and memory updates | The same, plus every change is a git commit you can read and undo |
| State | SQLite database, config and backups spread over the home | Plain files in one git repo; transcripts as JSONL |
| Approvals | Dangerous-command prompts | Per-role rule files: allow, ask, deny; once, always, never. With nobody there, nothing waits: the action is refused and written down as a problem |
| Secrets | `.env` and external vaults | A `.env` beside the skill that uses it; the folder you may read is the secret you hold; values never shown to the model |
| Context growth | Its own compressor with a helper model | Its own summary, asked for on the cached conversation (the default), or the API's built-in compaction |
| Models | Many providers | Claude through the Anthropic API or Vertex, or any server with the OpenAI chat completions API |
| Unfinished work | Kanban and scheduled jobs | A `problems/` folder: one file for each thing it could not finish |
| Clients | A gateway for many platforms | `mote --json`: prompts in and events out, as JSON lines |

What mote does not have: a messaging gateway (Telegram, Slack and so on), scheduled jobs,
subagents, a browser tool, voice or image generation.
For anything of that kind it expects a connector or a shell command.

The token figures are measurements from one real Hermes install running Claude Opus 5.5,
not general claims.

## Benchmark against Hermes

These numbers are from the mote of 2026-11-23 (commit `e891be5`) and have not been run again.
Since then the fixed prefix grew from 1.7K to about 2.1K tokens (problems, `mote fetch`, parallel
calls), and own compaction became the default. To run it yourself, on real Gumroad tasks that
anyone can clone, see [benchmarks/](benchmarks/README.md).

Six real requests taken from one team's Hermes history, each run once on Hermes and once
on mote (2026-11-23).

- **Same inputs.** Same model (Claude Opus 5.5, medium effort), same soul, same memory,
  and all 103 of the Hermes install's skills copied over unchanged.
- **Same starting point.** Each agent worked in its own throwaway clone of the repo as it
  stood just before the original request, with dependencies installed.
- **Nothing left the machine.** Pushing, GitHub, team-chat posting and writes outside the
  benchmark folder were blocked for both.
- **Graded without names.** A separate model scored each pair of reports and diffs from
  1 to 5 without being told which agent produced which.

| Request | Tokens sent: Hermes | mote | Cost: Hermes | mote | Time: Hermes | mote | Grade: Hermes | mote |
|---|---:|---:|---:|---:|---:|---:|:---:|:---:|
| Short Q&A from account data, no tools | 28K | 8K | $0.15 | $0.05 | 9s | 7s | 5 | 5 |
| "How do I share the app with a teammate?" (answer from the repo) | 187K | 71K | $0.46 | $0.17 | 23s | 20s | 4 | 3 |
| Image viewer: pinch to zoom by default | 797K | 278K | $1.21 | $0.45 | 199s | 97s | 3 | 4 |
| Profile: replace two links with an edit icon | 789K | 282K | $0.92 | $0.36 | 97s | 111s | 4 | 4 |
| Bug: Send takes two taps after dictating | 1,228K | 408K | $1.06 | $0.54 | 301s | 603s | 4 | 5 |
| Large Expo app: scroll to the first form error | 6,305K | 1,903K | $19.43 | $1.25 | 44 min | 6 min | 3 | 4 |
| **Total** | **9,333K** | **2,950K** | **$23.23** | **$2.81** | **54 min** | **20 min** | **3.8** | **4.2** |

Without the last request, where Hermes re-compacted its context many times, the totals
are $3.80 against $1.57 and 3,028K tokens against 1,047K.

Read these with care:

- **One run per request.** Differences of a grade point or a few seconds are noise.
- **The grades understate Hermes' reports.** Its console output was captured with diffs
  mixed in, and the grader marked that down. On the code itself the two were close: the
  dictation fix was the same change in both, and on the last request mote covered every
  form variant where Hermes covered two.
- **Hermes' tokens are undercounted, if anything.** Calls it makes to a helper model for
  compression are not in its session totals.
- **The benchmark found a mote bug.** mote first refused to run tests because it read
  `2>&1` as writing a file. That was fixed and mote's four code requests were rerun; the
  "share" answer was not, and the grader faulted it for a search that the bug had blocked.
- **Where mote's tokens went.** Listing 103 skills took the fixed cost from 1.7K to
  8.2K tokens per request, and after that it is accumulated shell output.
- Cost is at list prices: $4 in, $20 out, $0.20 cache read, $5 cache write per million.

```
mote                      chat
mote "do this"            one prompt, then exit (piped stdin is appended)
mote -c                   continue the last session
mote log | diff | undo    see and revert what the agent changed about itself
mote rules [role]         permission rules, and requests waiting for approval
mote fetch <url>          a web page as plain text (standard library only; asks first by default)
mote recall <words>       best-matching sections of memory, skills and problems
mote secret [folder NAME] list secrets by folder, or store one without the model seeing it
mote mcp [server [tool [json]]]   list or call connectors without the model
```

Flags: `-m model`, `-e effort`, `--role name`, `--yolo`. In chat: `/new /undo /cost /exit`.

`--yolo` runs every `ask` with no question. A `deny` rule still holds where the text of a command shows
the program. It cannot hold where the text does not: `x=sudo; $x ls` and `python3 -c "..."` run under `--yolo`.

## The home: `~/.mote`

```
SOUL.md                 who it is and how it talks
MEMORY.md               durable facts, any length; the top 4,000 chars ride in every request
skills/<name>/          what it knows about one subject, any length; SKILL.md is the way in
skills/<name>/.env      the secrets for that subject (never in git, never shown to the model)
problems/<name>.md      work it could not finish, one file each
connectors/<name>.py    MCP servers it can call
mcp.json                other MCP servers (same shape as Claude Desktop's file)
permissions/<role>.rules
config.json
sessions/               transcripts, one JSONL per session (not in git)
```

It is a git repo. After every turn the harness commits whatever changed, with your
prompt as the commit message. `mote log` is the history of the agent changing itself;
`mote undo` takes back the last change with a new commit, so nothing is lost; run it
again to step further back.

## Self-improvement

Skills are the mechanism. The prompt lists each skill as one line; the agent reads the
file before a matching task and fixes it when it turns out wrong. After any turn that
took `learn_after` or more tool calls (default 8), the harness asks once, on the
already-cached conversation, whether anything is worth keeping.

Knowledge has no size limit. A skill can be a book. What is limited is how much is
recalled at once: any single read returns at most 8,000 chars and says how much more
there is, and the agent is told to read a skill's opening and then fetch the part it
needs with `mote recall <words>`, which returns the best-matching sections (cut at
Markdown headings) across memory and skills. It is plain word matching over the files:
no embeddings, no index to rebuild when a skill changes. Memory works the same way: the top of `MEMORY.md` is always in mind, the rest
is searched. Cost follows what is recalled, not what is known.

A skill that is rarely needed can say `listed: false` in its frontmatter. It stays on disk
and `mote recall` still finds it, but the prompt shows only a count of such skills, not their lines.

## For a client

`mote --json` is one chat for a program instead of a person. It reads JSON lines on stdin and
writes one event per line on stdout. Start one process per chat; `--session <id>` continues one.

```
in   {"type": "prompt", "text": "fix the failing test"}
in   {"type": "stop"}                      ends the turn that is running; the next prompt steers

out  {"type": "session", "id": "20261124-101500-a1b2", "model": "claude-opus-5-5"}
out  {"type": "text", "text": "..."}       the reply, as it streams
out  {"type": "tool", "name": "bash", "summary": "bash  npm test"}
out  {"type": "tool_result", "name": "bash", "error": false, "output": "first 2,000 chars"}
out  {"type": "note", "text": "..."}       what the terminal shows in grey
out  {"type": "turn_end", "ok": true, "usage": {...}, "context": 18250, "problems": ["approve-bash-curl.md"]}
```

Nothing waits for an answer. An action that needs approval is refused and written to
`problems/`, and each `turn_end` names the open problems, so the client can show them.

## Problems

Skills hold what was solved. `problems/` holds what was not. When a turn ends with part of
the ask not done (a refused permission in an unattended run, a missing credential, a dead end),
the agent writes one file there and names it in its answer, so the work is not forgotten.
The prompt lists the open problems, one line each, and `mote recall` searches them. A problem
is not a goal: the agent leaves it alone until you ask, or until a task solves it. Then it
moves what it learned into a skill and deletes the file. `mote log` shows both steps.

## Secrets

A secret lives in the folder of the knowledge that uses it, and being allowed to read
that folder is what grants it. There is no separate vault and no separate access list.

```
~/.mote/.env                      held by any role that may read MEMORY.md
~/.mote/skills/github/.env        held by any role that may read skills/github/
~/.mote/skills/github/admin/.env  a higher tier, for roles that may read admin/ too
~/.mote/connectors/github.env     handed to the server `github` when it starts, and to nothing else
```

- `mote secret skills/github GH_TOKEN` prompts you and saves it (mode 600). `mote secret`
  lists names by folder.
- Held secrets are environment variables in the agent's shell commands. The model
  writes `$GH_TOKEN`; it never sees the value. Values are masked in every tool result
  before the model or the transcript gets it, and `.env` files are ignored by git.
- A role that may not read a folder never gets its secrets:
  `allow read ~/.mote/skills/github/*` but not `.../admin/*` is a read-only GitHub role.
- A value can point somewhere else: `GH_TOKEN=$(security find-generic-password -s gh -w)`
  runs once, the first time a command uses `$GH_TOKEN`, so the secret itself can stay in
  Keychain or 1Password.
- For a server in `mcp.json`, put the credential in `connectors/<name>.env` and write
  `$NAME` in the server's `env`, `args` or `headers`. `mcp.json` is committed; the
  `.env` is not, whatever `.gitignore` says.
- The harness's own model-provider key is never passed to shell commands or servers, and
  anything in your environment whose name looks like a key or token is masked in output.

Masking is by exact value, for values of four characters or more. A command that
transforms a secret (base64, reversing it) can still reveal it, so this guards against
accidents, not against a hostile prompt. Because every value in a `.env` is masked
wherever it appears, keep only real secrets there: a plain URL stored as a secret would
be masked in every file the agent reads.

## Permissions

One plain file per role. Each line is `allow|ask|deny  tool  pattern`, and the last
matching line wins.

```
default ask
allow read **
ask   read ~/.ssh/**
allow bash git status*
deny  bash sudo*
allow edit ~/code/app/*
allow mcp  servant.read_*
```

- `read` and `edit` patterns match the absolute path: `*` stays inside one folder, `**`
  crosses folders. Matching ignores case on macOS.
- `bash` patterns match each part of a command, split on `&& || ; | &`, and every part
  must pass. A part with `$(...)`, backticks or `>` is only covered by a rule that names
  it exactly. A path named in a command must also pass the `read` rules, so
  `cat ~/.ssh/id_rsa` asks even when `cat *` is allowed. Words are read as bash expands them (quotes, `~`, `$VAR`,
  globs, braces, an earlier `cd`); `cd ~/.ssh` asks too, and a word it can't work out asks. `command sudo`, `/usr/bin/sudo`
  and `FOO=1 sudo` are all still `sudo`.
  So are `if x; then sudo ls; fi`, `(sudo ls)`, `timeout 5 sudo`, `s"u"do`, `$(sudo ls)`,
  `bash -c 'sudo ls'` and `find . -exec sudo`. No wildcard allows a program in a variable (`$x`).
  A wildcard rule does not cover an option that runs code or writes a file (`rg --pre`,
  `git diff --output`), or a longer name (`ls*` is not `lsof`), in any of these commands.
- `mcp` patterns match `server.tool`. Starting a server runs code, so listing its tools
  (`server.`) is checked too.
- Connector files, `mcp.json`, `.env` files and the home's `.gitignore` ask before an
  edit by default, because they run as code, hold secrets, or decide what git ignores.
- The home's `.git` can run commands, so whatever the rules say, the edit tool never writes
  there and a command that names it always asks, like a change to the rules.
- At a prompt: once, always, no, never. "Always" and "never" append a line to the file.
- When nobody is there (cron, a pipe, a client), nothing waits for an answer: the action is
  refused and written down as a problem, `problems/approve-<rule>.md`, with the command and
  the rule that would allow it. Approve by adding that line to the rules file; the problem
  goes when the action next passes. `mote rules` lists what is waiting.
- Roles: `mote --role guest "..."` uses `permissions/guest.rules`. A role with no file can
  do nothing. Whatever launches mote for someone else chooses the role.
- The agent can't change the rules unattended, and is always asked when attended. The
  rules files are compared before and after every shell command and put back if they
  changed without your approval.

This is a policy layer, not a sandbox. Shell rules match text; a determined command can
hide what it does. For untrusted callers, give the role no `bash` at all.

## Connectors

mote speaks MCP (stdio and plain HTTP, tools only). No tool schema is put in the prompt:
the model sees server names, asks for a server's one-line tool list when it needs one,
and gets a full schema only if it calls a tool without its required arguments.

A connector is a Python file:

```python
# ~/.mote/connectors/calc.py
from mote.connector import tool, run

@tool
def add(a: int, b: int = 0) -> int:
    "Add two numbers."
    return a + b

run()
```

Type hints become the schema and the docstring the description. It is live as server
`calc` the moment the file exists, and `mote mcp calc add '{"a": 2}'` tests it for free.
It is an ordinary MCP server, so other clients can run it too. See `examples/connector.py`.

## Where the tokens go

- Fixed prefix (prompt plus tools) is about 2.1K tokens with an empty home. Each listed skill adds its
  name and up to 140 chars of its description, about 55 tokens at most.
- The system prompt is frozen for the session and history is append-only, so the prompt
  cache holds from the first request to the last.
- Long tool output is cut in the middle; the full text goes to a file the agent can grep.
- At `compact_at` input tokens (default 100k) older context is summarised. With `compaction: "own"` (the default)
  mote asks the model for a structured summary as one more request on the cached conversation, then keeps that summary and the last `keep_recent` tokens word for word, cut only before a
  user message, so no tool call loses its result. The session file gets a marker line and stays append-only.
  With `"api"` the API does it (Claude only). A home made before this default has `"api"` in its `config.json`.
- Every turn prints what it cost: `in · cached · out · $ · context`.

## Config

`~/.mote/config.json`: `provider` (`anthropic`, `vertex` or `openai`), `base_url`, `request`, `prices`, `vertex_project`,
`vertex_region`, `model`, `effort`, `fallback_model` (retry there if the main model
declines a request), `max_tokens`, `compact_at`, `compaction` (`own` or `api`), `keep_recent`, `memory_in_prompt`, `output_cap`,
`parallel` (`false` runs the tool calls of one reply in the order written, not at the same time), `learn_after`.

### Other models

`"provider": "openai"` talks to any server with the OpenAI chat completions API: OpenAI itself
(`OPENAI_API_KEY`), or a local or hosted server named in `base_url`, such as
`http://localhost:11434/v1`. Set `model` to a name that server knows. Compaction must be
`own`, which is the default. mote sends no `max_tokens` and no effort to these servers by
default; `request` adds fields to each request, such as `{"reasoning_effort": "medium"}`.
For the cost line, give `prices` as `[input, output, cached input]` in $ per million tokens.

## Development

```
uv venv && uv pip install -e .                  # installs mote and nothing else
.venv/bin/python -m unittest discover tests     # offline, no model calls
MOTE_HOME=/tmp/scratch mote "hello"             # a throwaway home
```

The loop speaks plain messages. Two files talk to a model API, over HTTPS with `urllib`:
`mote/providers/anthropic.py` and `mote/providers/openai.py`. The first reads the key from `ANTHROPIC_API_KEY` (or `ANTHROPIC_AUTH_TOKEN`) and honours `ANTHROPIC_BASE_URL`.
Vertex signs in with Google's application default credentials and runs no other program: the file named by
`GOOGLE_APPLICATION_CREDENTIALS`, else the one `gcloud auth application-default login` writes, else the
metadata server of a Google Cloud machine. A user login works; other credential types are refused.
`tests/test_replay.py` runs the whole loop against `tests/fake.py`, a provider that plays back scripted replies.
`tests/test_anthropic.py` checks that provider's request, stream reading, retries and fallback against recorded
event streams in `tests/streams/`, and `tests/test_openai.py` does the same for the other one with streams
written by hand. 166 tests, about 18 seconds.
