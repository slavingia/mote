"""The budget is only real if it fails the build, so the counter is tested like anything else."""
import importlib.util
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("loc", ROOT / "scripts" / "loc.py")
assert SPEC and SPEC.loader
loc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(loc)


class CountingTest(unittest.TestCase):
    def test_blank_lines_and_whole_line_comments_are_free(self):
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as handle:
            handle.write("# a comment\n\n    # an indented comment\nx = 1\n\ny = 2  # trailing counts\n")
            path = handle.name
        self.addCleanup(pathlib.Path(path).unlink)
        self.assertEqual(loc.count_lines(path), (2, 6))

    def test_a_docstring_counts_because_it_is_prose_in_the_code(self):
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as handle:
            handle.write('"""One.\n\nTwo.\n"""\n')
            path = handle.name
        self.addCleanup(pathlib.Path(path).unlink)
        self.assertEqual(loc.count_lines(path), (3, 4))

    def test_the_table_covers_every_module_in_the_package(self):
        modules = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "mote").rglob("*.py"))
        self.assertEqual(sorted(row[0] for row in loc.table()), modules)

    def test_the_budget_is_two_thousand_seven_hundred(self):
        self.assertEqual(loc.BUDGET, 2700)

    def test_mote_is_inside_the_budget(self):
        counted = loc.total()
        self.assertLessEqual(
            counted, loc.BUDGET,
            f"mote is {counted} lines; the budget is {loc.BUDGET}. Delete something before adding something.",
        )

    def test_over_budget_exits_non_zero(self):
        with tempfile.TemporaryDirectory() as home:
            module = pathlib.Path(home) / "mote" / "big.py"
            module.parent.mkdir(parents=True)
            module.write_text("x = 1\n" * (loc.BUDGET + 1))
            self.assertEqual(loc.main(["--root", home, "--quiet"]), 1)
        self.assertEqual(loc.main(["--quiet"]), 0)


if __name__ == "__main__":
    unittest.main()
