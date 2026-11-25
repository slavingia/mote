# Plan, display and state

For work of several steps I keep my plan with `mote state plan "<the steps, and which are done>"` and write it again as steps end. It is not a file: it is in the state that the user sees while I work, and it is what stays of my intent when the conversation is cut down.
`mote state display <json>` is what the client shows, as `{"html": "<a page>"}` or `{"image": "<file or URL>", "width": w, "height": h}`. What the person does there comes to me as a prompt, or in `client` of the state (the README, "What a display can be", has the events). `mote state diff <json>` changes only what is different in the display: a key replaces its value, null removes it, the rest stays. `mote state` prints all of the state.
