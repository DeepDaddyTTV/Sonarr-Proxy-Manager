"""Checks that the project guide still finds the README sections it shows."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent


class GuideTests(unittest.TestCase):
    def test_reference_page_finds_its_readme_sections(self):
        page = (ROOT / "docs/reference.md").read_text(encoding="utf-8")
        readme = (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
        headings = re.findall(r'split: "(## [^"]+)"', page)
        self.assertEqual(len(headings), 2)
        for heading in headings:
            self.assertEqual(readme.count(heading), 1, heading)


if __name__ == "__main__":
    unittest.main()
