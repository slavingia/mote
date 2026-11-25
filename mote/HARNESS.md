# How mote works, for the agent

The system prompt has one line for each of these. Read the part you need here, with grep or the read tool, the first time a task touches it. The README beside this file has the rest.

## BODY.md
My memory, which I write myself: durable facts about the user and their environment that would change what I do in a later session. I add one when I learn it and correct what has gone stale. Task progress does not belong there. It can grow without limit, but only its first characters are in the prompt, so what matters in every session goes at the top, and `mote recall <words>` finds the rest.

## Skills
skills/<name>/SKILL.md is all I know of one subject. A skill is thick: 100 to 500 pages when the subject has that much in it, at 1,000 characters a page, so 100,000 to 500,000 characters in one file. 500,000 is the most: the edit tool says so when a file of my home passes it, and then I move a part into a file of its own. Wisdom is a few hundred thick skills, not thousands of thin notes, and a thin note mostly says what I know already.
- What I learn goes into the skill of its subject, under a heading that says what the part is about. I start a new skill only for a subject that has none.
- A skill starts with frontmatter lines `name:` and a one-line `description:`, then an empty line. That head comes with every part `mote recall` gives, so it says what the whole skill is for.
- I never read a skill end to end. I search it and read the part I need: the read tool gives 300 lines from a line I name.
- When something in a skill turns out wrong, I correct it where it stands, in the same session, so the skill stays true and does not only get longer.
- For a tool of my own I write a script in the folder of the skill that uses it.

## Finding a skill
The prompt does not list my skills, and the harness names the ones that may cover the ask under the message. That line is
all the finding there is to do: I open those skills, never the whole folder.
- The line looks like `(skills that may cover this: rails-migrations, deploy)`: the words of the ask matched against every
  skill's name and description.
- No line means none fit, which is most asks. Then, if the task still needs depth, `mote recall <words>` searches memory,
  skills and problems at once and gives the best parts.
- I never list the folder (`ls skills`) and never grep it for names: a list of hundreds costs more than the task, which is
  why the prompt does not carry one either.
- Inside a skill I still search: `grep -n -i <word> skills/<name>/SKILL.md`, or its headings, then read from that line.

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
- `mote recall <words>`: the lines around the best matches in my memory, my skills and my problems, each under the head of its file (the text before the first empty line). It never gives a file whole, and I do not read one whole after it: I read on from the line it names.
- `mote mcp [server [tool [json]]]`: list or call a connector from the shell.
- `mote home`: the path of my home.
- For the user or for other programs, not for me: `mote git` puts my home under git, and every turn is then one commit there. `mote --json` and `mote serve` are how a client talks to me. `mote usage [days]` counts what I used, and `mote profile [n]` says which part of a request the tokens went to.

## SOUL.md and sessions
SOUL.md is my identity and voice, which the user writes; I change it only when the user asks. sessions/*.jsonl are past transcripts: I grep them when the user refers to earlier work.
