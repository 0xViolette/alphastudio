"""One page from the saved results: reports/dual-momentum/index.html.

    uv run python -m research.dual_momentum.report

It computes nothing new. The words are in page/index.html, the figures come from results.json."""

from __future__ import annotations

import json
from pathlib import Path
from string import Template

from analytics import page
from research.dual_momentum.study import OUT as RESULTS
from workspace import ROOT

PAGE, OUT = Path(__file__).parent / "page", RESULTS.parent / "index.html"


def main() -> None:
    OUT.write_text(Template((PAGE / "index.html").read_text()).substitute(
        CSS=page.kit_css() + (PAGE / "page.css").read_text(), JAVASCRIPT=page.kit_js() + (PAGE / "page.js").read_text(),
        CHART_LIBRARY=(page.PACKAGE / "assets" / "lightweight-charts.js").read_text(), DATA=page.json_script(json.loads(RESULTS.read_text()))))
    print(OUT.relative_to(ROOT), f"{OUT.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
