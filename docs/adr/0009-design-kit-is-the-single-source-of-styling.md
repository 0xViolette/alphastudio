# One design kit defines the styling for every UI

`ui/design/` holds the tokens, base styles, component classes, fonts, a chart theme and DOM builders. The Solid app imports it. The exported HTML reports inline it, with fonts as data URIs, through `analytics/page.py`. We did this because the exported reports had drifted into a separate look (own colours, own fonts, own components) from the app, and each new page would have drifted again.

## Considered Options

- **Keep per-page stylesheets and copy values**: rejected. That is how the reports ended up inconsistent.
- **Share only the tokens**: rejected. Components such as panels, tables and cards would still be written twice.
- **A component library in Solid**: rejected. The exported reports have no framework, and a plain-CSS kit also serves any future UI.

## Consequences

Changing a colour or a component happens once, in `ui/design/`, and shows up in the app and in every export. A page's own CSS holds only what is particular to it. The exports carry the kit inline, which adds about 120 KB (mostly fonts) per file. `ui/design/` sits at the repo root and is not packaged with the `analytics` wheel, so the exports must be built from a checkout; the server already assumes that. See `ui/design/README.md` for the contract.
