"""mote names no company, no product and no app that uses it (scripts/generic.py)."""
import importlib.util
import pathlib
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "generic.py"
spec = importlib.util.spec_from_file_location("generic", SCRIPT)
generic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generic)


class Generic(unittest.TestCase):
    def test_the_repository_names_no_company_product_or_app(self):
        self.assertEqual(generic.faults(), [])

    def test_a_name_in_a_line_or_in_a_file_name_is_found(self):
        word = generic.WORDS[0]
        self.assertTrue(generic.FOUND.search(f"skills/{word.upper()}/payouts"))
        self.assertFalse(generic.FOUND.search("skills/billing/payouts"))


if __name__ == "__main__":
    unittest.main()
