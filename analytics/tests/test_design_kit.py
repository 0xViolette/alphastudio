"""The design kit (design/) is the one place styling is defined: pages hold no
colour literals of their own, and the kit's own references resolve."""

import re
import unittest
from pathlib import Path

from analytics.page import KIT, kit_css, kit_js

ROOT = KIT.parent
COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(")
PAGE_FILES = [
    *ROOT.glob("ui/src/**/*.css"),
    *ROOT.glob("ui/src/**/*.ts"),
    *ROOT.glob("ui/src/**/*.tsx"),
    *ROOT.glob("analytics/assets/report.*"),
    *ROOT.glob("analytics/assets/montecarlo.*"),
    *ROOT.glob("analytics/templates/*.html"),
]


class DesignKitTests(unittest.TestCase):
    def test_pages_hold_no_colour_literals(self):
        offenders = {}
        for path in PAGE_FILES:
            text = re.sub(r"rgba\(0,\s*0,\s*0,\s*0\)", "", path.read_text(encoding="utf-8"))  # "transparent"
            found = COLOUR.findall(text)
            if found:
                offenders[str(path.relative_to(ROOT))] = sorted(set(found))
        self.assertEqual(offenders, {}, "use a design token (see design/README.md)")

    def test_every_import_and_font_exists(self):
        for stylesheet in KIT.glob("*.css"):
            for name in re.findall(r'@import "\./([^"]+)"', stylesheet.read_text()):
                self.assertTrue((KIT / name).is_file(), f"{stylesheet.name} imports {name}")
        for name in re.findall(r'url\("\./([^"]+)"\)', (KIT / "fonts.css").read_text()):
            self.assertTrue((KIT / name).is_file(), name)

    def test_static_pages_inline_the_kit_without_module_syntax(self):
        css, js = kit_css(), kit_js()
        self.assertNotIn("@import", css)
        self.assertNotIn("url(./", css)
        self.assertNotRegex(js, r"(?m)^export ")
        for name in ("chartOptions", "alpha", "token", "panel", "monthlyGrid"):
            self.assertIn(f"function {name}", js)

    def test_every_theme_defines_the_chart_colour_tokens_as_hex(self):
        tokens = (KIT / "tokens.css").read_text()
        for name in ("accent", "positive", "negative", "warning", "muted", "series-1", "series-6"):
            values = re.findall(rf"--{name}:\s*([^;]+);", tokens)
            self.assertTrue(values, name)
            for value in values:
                self.assertRegex(value.strip(), r"^#[0-9a-fA-F]{6}$", f"--{name} must be #rrggbb for alpha()")


if __name__ == "__main__":
    unittest.main()
