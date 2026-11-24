"""The senses: what the agent takes in that is not text. Each is a command for the shell and not a tool,
so it costs no tokens until it is used, and each runs a program that is on the machine. Nothing leaves it.

mote see <url>            a web page as a picture, by Chrome with no window. The read tool shows it to the model.
mote listen <file|url>    the words in a sound or a video, by whisper.cpp.
mote watch <file|url> [n] a video as n pictures with their times, by ffmpeg, and the words of its sound."""
import os
import re
import shlex
import shutil
import subprocess

from .fetch import address

CHROMES = ("chromium", "chromium-browser", "google-chrome", "chrome",
           "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
           "/Applications/Chromium.app/Contents/MacOS/Chromium")
UNSET = 'set "whisper" in config.json to the command of whisper.cpp with its model: "whisper-cli -m ~/models/ggml-base.en.bin"'


def run(command, timeout):
    try:
        result = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=timeout)
    except FileNotFoundError:
        raise RuntimeError(f"{command[0]} is not on this machine") from None
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[-300:] or f"{command[0]} failed")
    return result.stdout


def media(source):
    """What ffmpeg may open: a file that is there, or a web address. It can read much more, so nothing else passes."""
    if re.match(r"https?://", source):
        return source
    if not os.path.isfile(source):
        raise RuntimeError(f"no file {source}")
    return os.path.abspath(source)


def see(url, path, timeout=60):
    """Write a PNG of the page: 1280 wide, the first 2000 pixels down. MOTE_CHROME names another browser command."""
    chrome = shlex.split(os.environ.get("MOTE_CHROME", "")) or [c for c in CHROMES if shutil.which(c)][:1]
    if not chrome:
        raise RuntimeError("no Chrome or Chromium found; set MOTE_CHROME to the command")
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    result = subprocess.run([*chrome, "--headless", "--disable-gpu", "--hide-scrollbars", "--window-size=1280,2000",
                             f"--screenshot={path}", address(url)], capture_output=True, text=True, timeout=timeout)
    if not os.path.exists(path):
        raise RuntimeError(result.stderr.strip()[-300:] or "the browser wrote no picture")
    return path


def listen(source, whisper, folder, timeout=1800):
    """The words in a sound or a video. ffmpeg makes the 16 kHz sound that whisper.cpp reads; `whisper` is its command."""
    command = [os.path.expanduser(word) for word in shlex.split(whisper)]
    if not command:
        raise RuntimeError(UNSET)
    os.makedirs(folder, exist_ok=True)
    wav = os.path.join(folder, f"listen-{os.getpid()}.wav")
    try:
        run(["ffmpeg", "-v", "error", "-y", "-i", media(source), "-vn", "-ar", "16000", "-ac", "1", wav], timeout)
        return " ".join(run([*command, "-nt", "-np", "-f", wav], timeout).split()) or "(no words)"
    finally:
        if os.path.exists(wav):
            os.remove(wav)


def watch(source, whisper, folder, frames=8, timeout=600):
    """A video as text: the paths of `frames` pictures spread over its length, each with its time, then its words."""
    source, frames = media(source), max(1, min(int(frames), 60))
    seconds = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", source], timeout) or 0)
    os.makedirs(folder, exist_ok=True)
    stem, step, lines = os.path.join(folder, f"watch-{os.getpid()}-"), seconds / frames, []
    for i in range(frames):  # one exact seek for each picture, to the middle of its part, so each time is true
        at, path = (i + 0.5) * step, f"{stem}{i + 1:02}.jpg"
        run(["ffmpeg", "-v", "error", "-y", "-ss", f"{at:.2f}", "-i", source, "-frames:v", "1",
             "-vf", "scale='min(1024,iw)':-2", path], timeout)
        if os.path.exists(path):
            lines.append(f"{path}  {int(at) // 60}:{int(at) % 60:02}")
    try:
        said = listen(source, whisper, folder)
    except RuntimeError as e:  # no whisper, or a video with no sound
        said = f"(no words: {e})"
    return f"{len(lines)} pictures of {seconds:.0f} seconds. Read a file to look at it.\n" + "\n".join(lines) + f"\n\n# sound\n{said}"
