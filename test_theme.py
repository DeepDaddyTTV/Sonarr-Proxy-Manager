"""Checks that the manager and the project guide share one readable theme."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SHEETS = {name: (ROOT / name).read_text(encoding="utf-8") for name in ("styles.css", "docs/assets/wiki.css")}
GROUNDS = ("canvas", "surface", "surface-raised", "sidebar", "accent-soft")


def tokens(css: str) -> dict[str, dict[str, str]]:
    dark, light = re.findall(r"^:root[^{]*\{(.*?)^\}", css, re.S | re.M)[:2]
    read = lambda block: dict(re.findall(r"--([\w-]+): ([^;]+);", block))
    return {"dark": read(dark), "light": {**read(dark), **read(light)}}


def luminance(color: str) -> float:
    channels = (int(color[index:index + 2], 16) / 255 for index in (1, 3, 5))
    red, green, blue = (value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first: str, second: str) -> float:
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class ThemeTests(unittest.TestCase):
    def test_manager_and_guide_use_the_same_colors(self):
        manager, guide = (tokens(css) for css in SHEETS.values())
        for theme in ("dark", "light"):
            for name in guide[theme].keys() & manager[theme].keys():
                self.assertEqual(guide[theme][name], manager[theme][name], f"{theme} {name}")

    def test_text_is_at_least_12px(self):
        for name, css in SHEETS.items():
            sizes = re.findall(r"font(?:-size)?: (?:\d+ )?(\d+(?:\.\d+)?)px", css)
            self.assertTrue(sizes)
            self.assertEqual([size for size in sizes if float(size) < 12], [], name)

    def test_text_and_controls_have_enough_contrast(self):
        for theme, colors in tokens(SHEETS["styles.css"]).items():
            for ground in GROUNDS:
                for name, minimum in {"text": 4.5, "muted": 4.5, "quiet": 4.5, "accent": 4.5, "danger": 4.5, "edge": 3}.items():
                    self.assertGreaterEqual(contrast(colors[name], colors[ground]), minimum, f"{theme}: {name} on {ground}")
            for ink, fill in (("accent-ink", "accent"), ("danger-ink", "danger")):
                self.assertGreaterEqual(contrast(colors[ink], colors[fill]), 4.5, f"{theme}: {ink}")


if __name__ == "__main__":
    unittest.main()
