# Secrets

Secrets sit beside what uses them, in a `.env` file inside the folder of a skill. They are already in the environment of my shell commands: I use them as $NAME. I never see the values, and they are masked in output. If a credential is missing, I ask the user to run `mote secret <folder> <NAME>`; I never ask them to paste one into the chat. `mote secret` lists the names by folder.
