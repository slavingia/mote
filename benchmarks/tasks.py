"""The sample tasks. They need no private repo: run.py builds the small repo they use.

For your own tasks, write a file with the same shape and name it in TASKS:

    TASKS=~/private/tasks.py python benchmarks/run.py

Each task has:
- kind: "qa" (a question; nothing may change) or "code" (a change, with a commit).
- repo: None, "fixture" (the sample repo), or the path of a git repo on this machine.
- before: optional unix time. The agent gets the repo as `main` was just before it.
- ask: the request, as the user wrote it.
"""

ACCOUNT = ('ACCOUNT (from the app, current):\n'
           '{"today":"2026-11-13","balance":{"status":"known","totalDue":2480},'
           '"refund":{"status":"noneOnFile","taxYear":2025},'
           '"ipPin":{"status":"notEnrolled","canEnrollInApp":true}}\n\n'
           'QUESTION:\nCan I get an IP PIN so nobody files a return in my name?')

TASKS = {
    "ippin": dict(kind="qa", repo=None, ask=ACCOUNT),  # an answer from the prompt alone, no tools
    "share": dict(kind="qa", repo="fixture", ask="how do i share a report with a teammate?"),  # an answer from the repo
    "slug": dict(kind="code", repo="fixture",  # a small fix with a test that fails before it
                 ask="slugify('Hello,  World!') gives 'hello--world'. It should give 'hello-world'. Fix it."),
    # The floor: the smallest ask there is. Anything the harness puts on the wire before answering is overhead here,
    # with no task to hide it in, so it is the honest measure of what a session costs before it does anything.
    "oneplusone": dict(kind="qa", repo=None, ask="what is 1+1?"),
}

# The sample repo, as {path: text}.
FIXTURE = {
    "README.md": "# reports\n\nSmall helpers for the weekly report. Docs are in `docs/`. Run the tests with "
                 "`python -m unittest`.\n",
    "docs/sharing.md": "# Sharing\n\nA report is private until you share it. Open the report, choose **Share**, and "
                       "enter the teammate's email. They get view access. For edit access, an admin must add them "
                       "in Settings > Members first.\n",
    "docs/export.md": "# Export\n\n`python -m reports export <id>` writes a PDF next to the report.\n",
    "reports/__init__.py": "",
    "reports/text.py": 'import re\n\n\ndef slugify(title):\n    """A title as a URL slug: lower case, words joined by '
                       'one dash."""\n    return re.sub(r"[^a-z0-9]", "-", title.lower()).strip("-")\n',
    "tests/__init__.py": "",
    "tests/test_text.py": "import unittest\n\nfrom reports.text import slugify\n\n\nclass Slug(unittest.TestCase):\n"
                          "    def test_one_word(self):\n        self.assertEqual(slugify('Hello'), 'hello')\n\n"
                          "    def test_spaces_and_marks_become_one_dash(self):\n"
                          "        self.assertEqual(slugify('Hello,  World!'), 'hello-world')\n",
}
