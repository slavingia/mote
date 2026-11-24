"""Real tasks from Gumroad, which is open source, so anyone can run them:

    TASKS=benchmarks/gumroad.py python benchmarks/run.py --runs 3

Each code task is a pull request that was merged into antiwork/gumroad. The agent gets the repo as it was
just before the merge (`base`) and the problem in a user's words, without the fix. The grader also sees
what was really merged (`reference`). The first run clones the repo once into benchmarks/work/cache.

The clone has no installed dependencies and no database, so an agent can read and change code and run
what needs neither (ruby -c, a plain unit test), but not the full specs. Both agents work under the same limit.
"""
REPO = "https://github.com/antiwork/gumroad"

TASKS = {
    # Answers from the repo. `reference` is what a right answer holds.
    "queues": dict(kind="qa", repo=REPO, base="e5bca6033",
                   ask="i'm adding a background job that recalculates a seller's stats. which sidekiq queue do i "
                       "put it on, and how do i stop it from being enqueued twice?",
                   reference="CONTRIBUTING.md: queues are critical, default, low; pick the lowest that works, so `low` "
                             "here (critical is for receipt and purchase emails). Name the class with a Job suffix. "
                             "Dedupe with sidekiq-unique-jobs `lock: :until_executed`, and not `on_conflict: :replace`."),
    "migration": dict(kind="qa", repo=REPO, base="e5bca6033",
                      ask="i need to store one more boolean per user. can i just add a column to users?",
                      reference="No. CONTRIBUTING.md: do not add, remove or rename columns or indexes on `users` or "
                                "`purchases`; the tables are too large. Reuse a DEPRECATED_ flag (flag_shih_tzu) "
                                "or create a new table. Generate a migration with `rails g migration` after a rebase."),

    # Small fixes, one or two files.
    "payout500": dict(kind="code", repo=REPO, base="938652752c906553ac14fc95e55fd24991009deb",
                      reference="5317afa56cf3e07757dda00092a52b590497b21b",  # antiwork/gumroad#9263
                      ask="Sentry shows a 500 on POST /instant_payouts. The request body was "
                          '{"date": {"x": "2026-11-24"}}. Make a bad date param show the seller an error on the '
                          "balance page, not a 500."),
    "vat": dict(kind="code", repo=REPO, base="e5960449c7db1242b7a90343b9cbcdb2dae79695",
                reference="46d2bafcc8ffa1eef30eb4b574bf3a04234fc1b0",  # antiwork/gumroad#9235
                ask="Nigerian buyers pay 7.5% VAT on every digital product, e-books too. Educational books are "
                    "zero-rated there since 2026-01-01. When a seller has marked a product as an e-publication, "
                    "we should collect no Nigerian VAT on it. Other countries stay as they are."),
    "offercode": dict(kind="code", repo=REPO, base="016808e3704499a91082c98b0c991939f3f2c2fd",
                      reference="29a5e92f8ea5558364af11dbe75d2940734573b8",  # antiwork/gumroad#9250
                      ask="A seller made an offer code with a minimum amount, limited to some options of a product. "
                          "Every checkout with it fails with \"Sorry, you have not met the offer code's minimum "
                          "amount.\", even when the cart is well over the minimum. Find out why and fix it."),
    "carousel": dict(kind="code", repo=REPO, base="c17879ec2fd2b7ec1cb379d670c0a2e7a5156a8c",
                     reference="b437bc28976e624ccf88c75a743715c6df07c9e8",  # antiwork/gumroad#9241
                     ask="On Discover, the two arrow buttons of the featured products carousel have no name for "
                         "screen readers. They are announced as just \"button\". Name them."),

    # A change with a test across slices, and a new feature across five files.
    "cart": dict(kind="code", repo=REPO, base="a3a7e4a4fca41c269d72697475b0ffef430948d0",
                 reference="e5b95cbed2e4c393fa0455b93e2e229ec8ba80fa",  # antiwork/gumroad#9264
                 ask="A buyer with a long purchase history can't load checkout with a full cart of 50 items: the "
                     "query that looks up which cart products they already own times out at 30 seconds. On the "
                     "replica the query plan changes between 49 and 50 product ids. Fix it without changing which "
                     "purchases count as owned."),
    "balance": dict(kind="code", repo=REPO, base="3ba349c7cb1de0ac542eede612f997f9f5afbaaf",
                    reference="115542f5cf8e52906bf2f6c503dcde26a913d546",  # antiwork/gumroad#9262
                    ask="Add a read-only get_balance tool to our MCP server, so an assistant can answer \"what is "
                        "my balance and when is my next payout?\" for the connected seller. Use the same rules as "
                        "the Payouts page, and never show another account's data or the internal pause comment."),
}
