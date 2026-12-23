"""The exported pages run in a real browser: no script errors, and the charts,
panels and tables are drawn. Skipped when no Chrome is installed."""

import re
import shutil
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from analytics.ledger import replay
from analytics.montecarlo_report import build_payload, write_html as write_mc_html
from analytics.metrics import analyze
from analytics.montecarlo import MonteCarloConfig, run_montecarlo
from analytics.report import build_report, chart_payload, write_html

from .fixtures import backtest_of, rich_bars

CHROME = shutil.which("google-chrome") or shutil.which("chromium") or next(
    (path for path in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",) if Path(path).exists()),
    None,
)


def backtest_result():
    bars = [replace(bar, open=bar.close - 0.5, high=bar.close + 1, low=bar.close - 1) for bar in rich_bars()]
    benchmark = [10_000 * bar.close / bars[0].close for bar in bars]
    performance = analyze(
        bars, initial=10_000, strategy="fixture", data="fixture.csv", cost_model="fixture costs",
        benchmark_equity=benchmark,
    )
    return SimpleNamespace(
        backtest=backtest_of(bars),
        bars=bars,
        account=replay(bars, 10_000),
        performance=performance,
    )


def browse(page: Path):
    """The page's DOM after its scripts ran, and the browser's log."""
    with tempfile.TemporaryDirectory() as profile:
        run = subprocess.run(
            [CHROME, "--headless=new", "--disable-gpu", f"--user-data-dir={profile}", "--window-size=1400,3000",
             "--virtual-time-budget=8000", "--enable-logging=stderr", "--v=0", "--dump-dom", page.as_uri()],
            capture_output=True, text=True, timeout=120,
        )
    return run.stdout, run.stderr


@unittest.skipUnless(CHROME, "Chrome is not installed")
class RenderedPageTests(unittest.TestCase):
    def check(self, page, *, panels, charts):
        dom, log = browse(page)
        self.assertNotIn("Uncaught", log)
        self.assertGreaterEqual(dom.count('class="panel"'), panels)
        self.assertGreaterEqual(dom.count("<canvas"), charts)  # lightweight-charts draw on canvases
        return dom

    def assert_themed(self, dom):
        """The page took a theme, its switch offers the other with the sun/moon icon, and the firm's
        wordmark heads it."""
        theme = re.search(r'<html lang="en" data-theme="(dark|light)"', dom)[1]
        other = "light" if theme == "dark" else "dark"
        self.assertRegex(dom, rf'<button id="theme-toggle"[^>]*title="Switch to {other} theme"[^>]*><svg class="[^"]*theme-icon')
        self.assertIn("<strong>Sisyphus Research</strong><span>AlphaStudio</span>", dom)

    def test_backtest_report_draws(self):
        result = backtest_result()
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "report.html"
            write_html(page, build_report(result.performance), chart=chart_payload(result))
            dom = self.check(page, panels=10, charts=3)
        self.assert_themed(dom)
        self.assertIn("Yearly performance", dom)
        self.assertIn("Profit", dom)
        self.assertIn(f"{result.performance.metrics['pnl']:+,.0f}", dom)

    def test_montecarlo_report_draws(self):
        result = SimpleNamespace(**vars(backtest_result()))
        config = MonteCarloConfig(paths=200, block=3, sensitivity=True, sensitivity_paths=100, daily_paths=100, stationary_paths=100)
        analysis = run_montecarlo(result, config=config)
        payload = build_payload(analysis, title="Fixture · Monte Carlo", subtitle="fixture", meta=[], timings=analysis.timings, cache_note="none")
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "montecarlo.html"
            write_mc_html(page, payload)
            dom = self.check(page, panels=8, charts=6)
        self.assert_themed(dom)


if __name__ == "__main__":
    unittest.main()
