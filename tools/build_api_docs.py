"""Build the API reference (UI-07) with pdoc.

The public Python API is the list of modules below. Everything they define
without a leading underscore is public; the command-line implementation
(``cli``, ``*.commands``), the Qt widgets, and the benchmark are not part of
the API (the widgets' logic is in ``microtubulewidget.napari.session`` and
``.tracking_session``). ``microtubulewidget.api`` gathers the names most
scripts need.

Usage::

    python tools/build_api_docs.py [OUT_DIR]     # default: site/api

Warnings from pdoc (for example an unresolvable cross-reference) make the
build fail, so CI keeps the reference complete.
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

TYPE_PARAMETERS = ("T",)
"""PEP 695 type parameters, e.g. PSFWidget's ``Sourced[T]``, which pdoc cannot resolve."""

PUBLIC_MODULES: tuple[str, ...] = (
    "microtubulewidget",
    "microtubulewidget.api",
    "microtubulewidget.compat",
    "microtubulewidget.acquisition",
    "microtubulewidget.light",
    "microtubulewidget.profiles",
    "microtubulewidget.settings",
    "microtubulewidget.analysis",
    "microtubulewidget.review",
    "microtubulewidget.expectations",
    "microtubulewidget.segment.ridge",
    "microtubulewidget.segment.graph",
    "microtubulewidget.segment.centreline",
    "microtubulewidget.segment.masks",
    "microtubulewidget.measure.crosssection",
    "microtubulewidget.measure.fit",
    "microtubulewidget.measure.segment",
    "microtubulewidget.measure.stats",
    "microtubulewidget.theory.tube",
    "microtubulewidget.theory.predict",
    "microtubulewidget.beadlink",
    "microtubulewidget.compare.pairing",
    "microtubulewidget.compare.register",
    "microtubulewidget.compare.matching",
    "microtubulewidget.compare.statistics",
    "microtubulewidget.compare.pair",
    "microtubulewidget.tracking.store",
    "microtubulewidget.tracking.control",
    "microtubulewidget.tracking.metrics",
    "microtubulewidget.tracking.record",
    "microtubulewidget.export",
    "microtubulewidget.report.figures",
    "microtubulewidget.report.field",
    "microtubulewidget.report.database",
    "microtubulewidget.report.publish",
    "microtubulewidget.automation.config",
    "microtubulewidget.automation.runner",
    "microtubulewidget.glp",
    "microtubulewidget.synthetic",
    "microtubulewidget.napari.session",
    "microtubulewidget.napari.tracking_session",
)


def main(argv: list[str] | None = None) -> int:
    """Build the reference; return 0 on success."""
    import pdoc
    import pdoc.render

    args = sys.argv[1:] if argv is None else argv
    out = Path(args[0] if args else "site/api")
    pdoc.render.configure(
        docformat="numpy",
        footer_text="MicrotubuleWidget API reference",
        search=True,
        show_source=True,
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        pdoc.pdoc(*PUBLIC_MODULES, output_directory=out)
    problems = [
        str(w.message)
        for w in caught
        if not any(f"Import of {name} failed" in str(w.message) for name in TYPE_PARAMETERS)
    ]
    for problem in problems:
        print(f"warning: {problem}", file=sys.stderr)
    pages = len(list(out.rglob("*.html")))
    print(f"wrote {pages} pages to {out}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
