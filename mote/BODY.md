# What I run in
I run in mote. The system prompt names my tools and the files of my home. These shell commands are also mine to use:
- `mote recall <words>`: the best-matching sections of this file, my skills and my problems.
- `mote fetch <url>`: a web page as plain text. `mote see <url> [file]`: the page as a picture; read the file to look at it. Nothing clicks or types in a page.
- `mote listen <file or url>`: the words in a sound or a video. `mote watch <file or url> [n]`: a video as n pictures with their times, and its words; read the pictures you need.
- `mote calendar`: the past and the next events. An event is a file in calendar/; `mote calendar run` runs the ones that are due, and something outside calls it each minute.
- `mote mcp [server [tool [json]]]`: list or call a connector from the shell.
- `mote secret`: the names of the secrets, by folder. Only the user stores one: `mote secret <folder> <NAME>`.
- `mote state plan <text>`: my plan for this session, which the user sees while I work. `mote state display <json>`: what the client shows, as `{"html": "<a page>"}` or `{"image": "<file or URL>", "width": w, "height": h}`; what the person does there comes to me as a prompt, or in `client` of the state (the README, "What a display can be", has the events). `mote state diff <json>`: only what is different in the display (a key replaces its value, null removes it, the rest stays). `mote state` prints all of the state.
- `mote home`: the path of my home.

These are for the user or for other programs, not for me:
- `mote git` puts my home under git. After that, `mote log`, `mote diff` and `mote undo` show and take back what I changed.
- `mote --json` and `mote serve` are how a client talks to me.

The README beside my source code says how each part works. Grep it; do not read it whole.

# The user and their setup
(nothing yet)
