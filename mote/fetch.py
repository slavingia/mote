"""mote fetch <url>: a web page as plain text. Standard library only: no browser, no JavaScript,
no search. It is a command for the shell and not a tool, so it costs no tokens until it is used,
and the bash rules decide whether it may run.

mote shot <url>: the page as a picture, for what the text does not show. It runs the Chrome that
is on the machine, once, with no window; the read tool shows the picture to the model."""
import os
import re
import shlex
import shutil
import subprocess
import urllib.request
from html.parser import HTMLParser

SKIP = {"script", "style", "noscript", "svg", "template"}  # their text is not on the page
BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "table", "ul", "ol",
         "section", "article", "header", "footer", "blockquote", "dt", "dd", "hr", "title"}
LIMIT = 2_000_000  # bytes read from one page


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        self.skip += tag in SKIP
        self.out.append("\n" * (tag in BLOCK))

    def handle_endtag(self, tag):
        self.skip = max(0, self.skip - (tag in SKIP))
        self.out.append("\n" * (tag in BLOCK))

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


CHROMES = ("chromium", "chromium-browser", "google-chrome", "chrome",
           "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
           "/Applications/Chromium.app/Contents/MacOS/Chromium")


def address(url):
    return url if re.match(r"https?://", url) else "https://" + url  # never file: or another scheme


def shot(url, path, timeout=60):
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


def fetch(url, timeout=30):
    url = address(url)
    request = urllib.request.Request(url, headers={"User-Agent": "mote"})
    with urllib.request.urlopen(request, timeout=timeout) as r:
        html = "html" in r.headers.get_content_type()
        text = r.read(LIMIT).decode(r.headers.get_content_charset() or "utf-8", errors="replace")
    if html:
        page = Text()
        page.feed(text)
        text = "".join(page.out)
    lines = [" ".join(line.split()) for line in text.splitlines()] if html else text.splitlines()
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
