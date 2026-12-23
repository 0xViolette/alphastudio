"""Self-contained HTML pages built from the design kit (ui/design/) and a template.

The kit is the only source of styling: its CSS is inlined with the fonts as
data URIs, and its chart helpers are inlined ahead of the page's own script.
"""

import base64
import html
import json
import re
from pathlib import Path
from string import Template

PACKAGE = Path(__file__).parent
KIT = PACKAGE.parent / "ui" / "design"


def json_script(data) -> str:
    """JSON that is safe to inline in a <script> element."""
    return (
        json.dumps(data, allow_nan=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _inline_imports(path: Path) -> str:
    """The stylesheet with each `@import "./x.css";` replaced by that file."""
    return re.sub(
        r'@import "\./([^"]+)";',
        lambda match: _inline_imports(path.parent / match.group(1)),
        _read(path),
    )


def _inline_fonts(css: str) -> str:
    def data_uri(match):
        font = (KIT / match.group(1)).read_bytes()
        return f'url("data:font/woff2;base64,{base64.b64encode(font).decode()}")'

    return re.sub(r'url\("\./([^"]+\.woff2)"\)', data_uri, css)


def kit_css() -> str:
    return _inline_fonts(_inline_imports(KIT / "index.css"))


def kit_js() -> str:
    """The kit's scripts as plain declarations: one script, so their imports of
    each other go, and so does `export`."""
    scripts = (_read(KIT / name) for name in ("charts.js", "components.js", "montecarlo.js"))
    plain = (re.sub(r'^import .* from "\./[^"]+";\n', "", script, flags=re.MULTILINE) for script in scripts)
    return "\n".join(re.sub(r"^export ", "", script, flags=re.MULTILINE) for script in plain)


def render_page(name: str, *, title: str, data: dict) -> str:
    """templates/<name>.html with the kit, assets/<name>.{css,js} and the
    charting library inlined. `data` maps template placeholders to the JSON
    they carry."""

    def asset(relative: str) -> str:
        return _read(PACKAGE / relative)

    return Template(asset(f"templates/{name}.html")).substitute(
        TITLE=html.escape(title),
        CSS=kit_css() + asset(f"assets/{name}.css"),
        JAVASCRIPT=kit_js() + asset(f"assets/{name}.js"),
        CHART_LIBRARY=asset("assets/lightweight-charts.js"),
        **{placeholder: json_script(value) for placeholder, value in data.items()},
    )


def write_page(path: Path, name: str, *, title: str, data: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_page(name, title=title, data=data), encoding="utf-8")
