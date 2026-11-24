"""Recall by search, not by loading. Knowledge is cut into sections at Markdown headings
(long sections into 40-line windows) and the sections that share the most words with the
query come back. No index to build or go stale: the files are the index."""
import re

from .home import HOME


def sections(text):
    start, lines = 1, []
    for n, line in enumerate(text.splitlines(), 1):
        if (line.startswith("#") or len(lines) >= 40) and lines:
            yield start, "\n".join(lines)
            start, lines = n, []
        lines.append(line)
    if lines:
        yield start, "\n".join(lines)


def recall(query, limit=5, width=1200):
    terms = {t for t in re.findall(r"\w+", query.lower()) if len(t) > 2}
    hits = []
    for path in [HOME / "MEMORY.md", *sorted(HOME.glob("skills/**/*.md")), *sorted(HOME.glob("problems/*.md"))]:
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        for line, chunk in sections(text):
            low = chunk.lower()
            found = [t for t in terms if t in low]
            if found:
                density = sum(low.count(t) for t in found) / (1 + len(chunk) / 1000)
                hits.append((len(found), density, f"{path.relative_to(HOME)}:{line}", chunk.strip()))
    hits.sort(key=lambda h: (-h[0], -h[1]))
    return "\n\n".join(
        f"## {where}\n{chunk[:width]}{' ...' if len(chunk) > width else ''}" for _, _, where, chunk in hits[:limit]
    ) or "nothing found"
