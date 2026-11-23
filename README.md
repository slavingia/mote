# mote

A small single agent that is careful with tokens. One model, one loop, four tools,
and a home directory under git that holds everything it knows about itself.

About 1,400 lines of Python. One dependency (`anthropic`).

## How it differs from Hermes

mote keeps the idea that makes [Hermes Agent](https://github.com/NousResearch/hermes-agent)
good, an agent that improves itself by rewriting its own skills, and drops most of the rest.

| | Hermes | mote |
|---|---|---|
| Size | Hundreds of files; the CLI alone is 16,000 lines | About 1,400 lines in 9 files |
| Tools in every request | Dozens of schemas (terminal, files, browser, vision, kanban, cron, delegation, ...) | Four: `bash`, `read`, `edit`, `mcp` |
| Fixed cost per request | About 28K tokens from the CLI, about 40K through the gateway | About 1.7K tokens; about 8K with 103 skills listed |
| Agents | Subagents and delegation | One agent, one conversation |
| MCP servers | Every tool schema loaded into the prompt | Server names only; tool lists and schemas fetched when needed |
| Skills | Loaded whole on every use, however large they have grown | Any length, read in pieces: at most 8,000 chars per read, with `mote recall` to find the section |
| Self-improvement | Skill and memory updates | The same, plus every change is a git commit you can read and undo |
| State | SQLite database, config and backups spread over the home | Plain files in one git repo; transcripts as JSONL |
| Approvals | Dangerous-command prompts | Per-role rule files: allow, ask, deny; once, always, never |
| Secrets | `.env` and external vaults | A `.env` beside the skill that uses it; the folder you may read is the secret you hold; values never shown to the model |
| Context growth | Its own compressor with a helper model | The API's built-in compaction |
| Models | Many providers | Claude, through the Anthropic API or Vertex |

What mote does not have: a messaging gateway (Telegram, Slack and so on), scheduled jobs,
subagents, a browser tool, voice, image generation, or support for other model providers.
For anything of that kind it expects a connector or a shell command.

The token figures are measurements from one real Hermes install running Claude Opus 5.5,
not general claims.

```
mote                      chat
mote "do this"            one prompt, then exit (piped stdin is appended)
mote -c                   continue the last session
mote log | diff | undo    see and revert what the agent changed about itself
mote rules [role]         permission rules, and requests waiting for approval
mote recall <words>       best-matching sections of memory and skills
mote secret [folder NAME] list secrets by folder, or store one without the model seeing it
mote mcp [server [tool [json]]]   list or call connectors without the model
```

Flags: `-m model`, `-e effort`, `--role name`, `--yolo`. In chat: `/new /undo /cost /exit`.

## The home: `~/.mote`

```
SOUL.md                 who it is and how it talks
MEMORY.md               durable facts, any length; the top 4,000 chars ride in every request
skills/<name>/          what it knows about one subject, any length; SKILL.md is the way in
skills/<name>/.env      the secrets for that subject (never in git, never shown to the model)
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
  `cat ~/.ssh/id_rsa` asks even when `cat *` is allowed. `command sudo`, `/usr/bin/sudo`
  and `FOO=1 sudo` are all still `sudo`.
- `mcp` patterns match `server.tool`. Starting a server runs code, so listing its tools
  (`server.`) is checked too.
- Connector files, `mcp.json`, `.env` files and the home's `.gitignore` ask before an
  edit by default, because they run as code, hold secrets, or decide what git ignores.
- At a prompt: once, always, no, never. "Always" and "never" append a line to the file.
- When nobody is there (cron, a pipe), `ask` means no: the action is refused and the rule
  that would allow it is appended to `permissions/pending.txt`. Approve by moving the line
  into a rules file.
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

- Fixed prefix (prompt plus tools) is about 1.5k tokens.
- The system prompt is frozen for the session and history is append-only, so the prompt
  cache holds from the first request to the last.
- Long tool output is cut in the middle; the full text goes to a file the agent can grep.
- At `compact_at` input tokens (default 100k) the API summarises older context.
- Every turn prints what it cost: `in · cached · out · $ · context`.

## Config

`~/.mote/config.json`: `provider` (`anthropic` or `vertex`), `vertex_project`,
`vertex_region`, `model`, `effort`, `fallback_model` (retry there if the main model
declines a request), `max_tokens`, `compact_at`, `memory_in_prompt`, `output_cap`,
`learn_after`.

## Development

```
uv venv && uv pip install -e .
.venv/bin/python -m unittest discover tests     # offline, no model calls
MOTE_HOME=/tmp/scratch mote "hello"             # a throwaway home
```
