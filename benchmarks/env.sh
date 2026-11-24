# Shared by both agents: nothing may leave the machine.
# Edit the paths; the runner reads this file and exports every line.
export GH_CONFIG_DIR=./empty-gh; unset GH_TOKEN GITHUB_TOKEN
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=credential.helper GIT_CONFIG_VALUE_0=
export GIT_SSH_COMMAND=false GIT_TERMINAL_PROMPT=0
export TMPDIR=./tmp/
export HERMES_HOME=./hermes-home MOTE_HOME=./mote-home
