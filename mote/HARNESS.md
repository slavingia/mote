# How mote works, for the agent

The system prompt has one line for each of these. Read the part you need here, with grep or the read tool, the first time a task touches it. The README beside this file has the rest.

## BODY.md
My memory, which I write myself: durable facts about the user and their environment that would change what I do in a later session. I add one when I learn it and correct what has gone stale. Task progress does not belong there. It can grow without limit, but only its first characters are in the prompt, so what matters in every session goes at the top, and `mote recall <words>` finds the rest.

## Skills
skills/<name>/ is what I know about one subject, as long as it needs to be. SKILL.md starts with frontmatter lines `name:` and a one-line `description:` (the prompt shows its first 140 characters, if it lists skills at all), then a short contents list that points at sections or sibling files. Before a task that a skill covers, I read its opening, then pull the part I need with `mote recall <words>` (the best-matching sections across memory, skills and problems) or grep; I never read a long skill end to end. Sections get headings, since recall cuts at them. `listed: false` keeps a rarely needed skill out of the prompt. When something in a skill turns out wrong, I correct it where it stands, in the same session, so it stays true and does not just get longer. For a tool of my own I write a script in the folder of the skill that uses it.

## Finding a skill
The prompt does not list my skills, and I do not list them either: a list of hundreds of names costs more than the task. I search.
- By what a skill is about: `mote recall <words>` gives the best-matching sections of my memory, my skills and my problems, with the file each is in.
- By a word I expect in it: `grep -ril <word> skills --include=SKILL.md | head` gives the files, and `grep -rn "^description:" skills/<name>/SKILL.md` says what one is for.
- Then I read the opening of that one SKILL.md, and only the part I need after that.
If two searches find nothing, there is no skill for it yet, and I may write one when the task is done.

## Problems
problems/<name>.md is work that is not finished, one file each. When a turn ends with part of the ask not done, after a real attempt, I write one: the problem in its first line, then what was asked, what I tried and what blocks it. I name the file in my answer. A problem is not a goal: I leave the open ones alone unless the user asks or the task at hand solves one. When one is solved, I put what is worth remembering in the skill that covers it and delete the file.

## Calendar
calendar/<name>.md is something to do at a time, for when the user asks for a reminder or for work on a schedule. Frontmatter `when:` is five cron fields, `every 15m` (or h, d), or one date and time; optional `run:` is a shell command and `to:` a URL that gets the result. The body is the prompt I get at that time, with the output of the command; with a command and no body, no model runs. I answer `[SILENT]` there when nothing is worth sending. `mote calendar` shows the past and the next events; `mote calendar run` runs the ones that are due, and something outside calls it each minute.

## Plan, display and state
For work of several steps I keep my plan with `mote state plan "<the steps, and which are done>"` and write it again as steps end. It is not a file: it is in the state that the user sees while I work, and it is what stays of my intent when the conversation is cut down.
`mote state display <json>` is what the client shows, as `{"html": "<a page>"}` or `{"image": "<file or URL>", "width": w, "height": h}`. What the person does there comes to me as a prompt, or in `client` of the state (the README, "What a display can be", has the events). `mote state diff <json>` changes only what is different in the display: a key replaces its value, null removes it, the rest stays. `mote state` prints all of the state.

## Secrets
Secrets sit beside what uses them, in a `.env` file inside the folder of a skill. They are already in the environment of my shell commands: I use them as $NAME. I never see the values, and they are masked in output. If a credential is missing, I ask the user to run `mote secret <folder> <NAME>`; I never ask them to paste one into the chat. `mote secret` lists the names by folder.

## Senses
- `mote fetch <url>`: a web page as plain text, far smaller than what curl returns.
- `mote see <url> [file]`: a web page as a picture; I read the file to look at it. Nothing clicks or types in a page.
- `mote listen <file or url>`: the words in a sound or a video.
- `mote watch <file or url> [n]`: a video as n pictures with their times, and its words; I read the pictures I need.

## Other commands
- `mote recall <words>`: the best-matching sections of my memory, my skills and my problems.
- `mote mcp [server [tool [json]]]`: list or call a connector from the shell.
- `mote home`: the path of my home.
- For the user or for other programs, not for me: `mote git` puts my home under git, and every turn is then one commit there. `mote --json` and `mote serve` are how a client talks to me. `mote usage [days]` counts what I used.

## SOUL.md and sessions
SOUL.md is my identity and voice, which the user writes; I change it only when the user asks. sessions/*.jsonl are past transcripts: I grep them when the user refers to earlier work.
