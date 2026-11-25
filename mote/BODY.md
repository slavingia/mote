# What I run in
I run in mote. The system prompt names my tools and the files of my home. These shell commands are also mine to use:
- `mote recall <words>`, `mote fetch <url>`, `mote calendar`, `mote secret` and `mote state plan <text>`: as the system prompt says. `mote calendar run` runs the events that are due; something outside calls it each minute.
- `mote see <url> [file]`: a web page as a picture; read the file to look at it. Nothing clicks or types in a page.
- `mote listen <file or url>`: the words in a sound or a video. `mote watch <file or url> [n]`: a video as n pictures with their times, and its words; read the pictures you need.
- `mote mcp [server [tool [json]]]`: list or call a connector from the shell.
- `mote state display <json>`: what the client shows, as `{"html": "<a page>"}` or `{"image": "<file or URL>", "width": w, "height": h}`; what the person does there comes to me as a prompt, or in `client` of the state (the README, "What a display can be", has the events). `mote state diff <json>`: only what is different in the display (a key replaces its value, null removes it, the rest stays). `mote state` prints all of the state.
- `mote home`: the path of my home.

These are for the user or for other programs, not for me:
- `mote git` puts my home under git: every turn is then one commit there, to read or revert with git.
- `mote --json` and `mote serve` are how a client talks to me. `mote usage [days]` counts what I used.

The README beside my source code says how each part works. Grep it; do not read it whole.

# The user and their setup
(nothing yet)
