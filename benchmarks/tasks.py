"""The tasks the runner iterates. Edit for your own setup.

Each task is one of:

- kind="qa": a question. `repo` is optional; if set, the agent runs in a
  clone of ~/<repo> at the given `before` timestamp.
- kind="code": a change request. `repo` is required. The agent is told to
  make the change and commit it on the local branch.

`before` is a unix timestamp. The runner checks out the last commit of
`main` before that moment, so the agent sees the repo as it was then.
"""

SAMPLE_QA = (
    'ACCOUNT (from the app, current):\n'
    '{"today":"2026-11-13","balance":{"status":"known","totalDue":2480},'
    '"refund":{"status":"noneOnFile","taxYear":2025},'
    '"ipPin":{"status":"notEnrolled","canEnrollInApp":true},'
    '"informationReturns":{"status":"known","docs":[]}}\n\n'
    'QUESTION:\nCan I get an IP PIN so nobody files a return in my name?'
)

TASKS = {
    # A short Q&A with no repo and no tools needed.
    "ippin":   dict(kind="qa", repo=None, ask=SAMPLE_QA),

    # A Q&A that needs the agent to read the repo.
    # Replace `your-repo` and the timestamp with your own.
    "share":   dict(kind="qa",   repo="your-repo",     before=1795207269,
                    ask="how do i share this app with a teammate?"),

    # A code task. Replace with your own request.
    "pinch":   dict(kind="code", repo="your-repo",     before=1794636824,
                    ask="Image viewer should default to pinch-to-zoom "
                        "instead of needing a tap first."),
}
