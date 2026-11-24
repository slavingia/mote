"""Secrets live beside the knowledge that uses them. The folder is the vault.

    ~/.mote/.env                      held by any role that may read BODY.md
    ~/.mote/skills/github/.env        held by any role that may read skills/github/
    ~/.mote/skills/github/admin/.env  a higher tier, for roles that may read admin/ too
    ~/.mote/connectors/github.env     given to the server `github` when it starts, and to nothing else

Being allowed to read a folder is what grants its secrets, so the permission rules
that already cover files cover credentials too. Held secrets become environment
variables for shell commands. The model works with names ($GITHUB_TOKEN); values are
masked in everything it reads and never reach the transcript.

A value may point elsewhere instead of holding the secret: a line like
    TOKEN=$(security find-generic-password -s github -w)
runs the command the first time a shell command uses $TOKEN, and uses its output.
"""
import os
import re
import subprocess
from pathlib import Path

from .home import HOME, config

POINTER = re.compile(r"\$\((.+)\)\Z", re.S)
PROVIDER = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "MOTE_KEY")  # the harness's own credentials stay with the harness
SENSITIVE = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL", re.I)
followed = {}  # value -> name, for every pointer followed in this process, so its output is masked too


def harness():
    """The names of the harness's own credentials: the fixed ones, and each key that config.json names."""
    cfg = config()
    return {*PROVIDER, cfg["key"], *(m.get("key") for m in cfg["models"].values())}


def parse(path):
    found = {}
    try:
        lines = Path(path).read_text().splitlines()
    except OSError:
        return found
    for line in lines:
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            name, value = line.split("=", 1)
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            found[name.strip().removeprefix("export ").strip()] = value
    return found


def resolve(name, value):
    pointer = POINTER.match(value)
    if not pointer:
        return value
    try:
        out = subprocess.run(pointer.group(1), shell=True, capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        out = ""
    if out:
        followed[out] = name
    return out


def files():
    return [p for p in HOME.rglob("*.env") if ".git" not in p.parts and p.is_file()]


def for_connector(name):
    """A server is started with its own secrets file and nothing else."""
    return {k: resolve(k, v) for k, v in parse(HOME / "connectors" / f"{name}.env").items()}


def store(folder, name, value):
    """Used by `mote secret`, so a credential can be saved without passing through the model."""
    path = (HOME / folder).resolve()
    path = path if path.name.endswith(".env") else path / ".env"
    if HOME != path and HOME not in path.parents:
        raise ValueError("secrets live inside the home")
    path.parent.mkdir(parents=True, exist_ok=True)
    kept = [line for line in (path.read_text().splitlines() if path.exists() else [])
            if line.split("=", 1)[0].strip() != name]
    path.write_text("\n".join(kept + [f"{name}={value}"]) + "\n")
    path.chmod(0o600)
    return path


class Secrets:
    def __init__(self, perms):
        self.perms = perms
        self.resolved = {}

    def held(self):
        """Every secret in a folder this role may read. Deeper folders override shallower ones.
        Re-scanned each time, so a secret stored mid-session is there for the next command."""
        found = {}
        for f in sorted(files(), key=lambda p: len(p.parts)):
            if f.name != ".env":
                continue  # connectors/<name>.env belongs to that server, not to the shell
            probe = f.parent / ("BODY.md" if f.parent == HOME else "SKILL.md")
            if self.perms.decide("read", str(probe)) == "allow":
                found.update(parse(f))
        return found

    def env(self, cmd):
        """Environment for one shell command. A pointer is followed only when the command uses $NAME."""
        kept = harness()
        out = {k: v for k, v in os.environ.items() if k not in kept}
        for name, value in self.held().items():
            if not POINTER.match(value):
                out[name] = value
            elif re.search(r"\$\{?" + re.escape(name) + r"\b", cmd):
                if name not in self.resolved:
                    self.resolved[name] = resolve(name, value)
                out[name] = self.resolved[name]
        return out

    def scrub(self, text):
        """Mask every secret value before text reaches the model: all of the home's, held or not,
        every pointer's output, and anything in the harness's own environment that looks like one."""
        if not isinstance(text, str):
            return text
        pairs = set(followed.copy().items())  # a parallel call may follow a pointer meanwhile
        for f in files():
            pairs |= {(v, k) for k, v in parse(f).items() if len(v) >= 4 and not POINTER.match(v)}
        kept = harness()
        pairs |= {(v, k) for k, v in os.environ.items() if len(v) >= 8 and (k in kept or SENSITIVE.search(k))}
        for value, name in sorted(pairs, key=lambda p: -len(p[0])):
            text = text.replace(value, f"${name}")
        return text


def masked(path):
    """What reading a secrets file shows: the names, never the values."""
    names = parse(path)
    return "\n".join(f"{n}=(set; available to shell commands as ${n})" for n in names) or "(no secrets here)"
