# Licence audit (T0.5, NFR-11)

**Date:** 2026-12-08 · **Checked by:** `python tools/check_licenses.py --list` (also run in CI)

MicrotubuleWidget is MIT-licensed. All runtime dependencies must be compatible
with distribution under MIT; GPL and AGPL dependencies are not adopted.

## Direct runtime dependencies

| Package | Licence | Why |
|---|---|---|
| `psfwidget` | MIT | Readers, theory, tracking engine, reports, automation (D-01). Its own audit: [PSFWidget LICENSE_AUDIT](https://github.com/CU-IBIF/PSFWidget/blob/main/docs/LICENSE_AUDIT.md) |
| `numpy` | BSD-3-Clause | Arrays |
| `scipy` | BSD-3-Clause | Fits, interpolation, statistics |
| `scikit-image` | BSD-3-Clause | Hessian ridge filters, skeletonisation (SEG-01, SEG-02) |
| `packaging` | Apache-2.0 / BSD-2-Clause | Version check of PSFWidget (NFR-13) |

## Optional dependencies

| Extra | Package | Licence | Why |
|---|---|---|---|
| `napari` | `napari[pyside6]` | BSD-3-Clause (napari); LGPL-3.0 (PySide6, Qt) | napari plugin (IMP-10), as in PSFWidget. PySide6 is LGPL: used as an unmodified, dynamically linked library installed by the user, which LGPL permits with MIT code; not bundled |

The `napari` extra is not installed in CI's licence check; it is the same
stack PSFWidget audits for its own plugin.

`scikit-image` brings `networkx` (BSD-3), `pillow` (MIT-CMU), `imageio`
(BSD-2), `lazy-loader` (BSD-3), and `tifffile` (BSD-3). PSFWidget brings its
format readers (`nd2`, `czifile`, `liffile`, `tifffile`: BSD).

## Result (2026-12-08)

55 packages in the installed development environment (runtime, test, and
development extras), 0 violations. The only weak-copyleft licence is
`pathspec` (MPL-2.0), a development tool (via mypy/pre-commit), not
distributed with the package.

## Not adopted

| Package | Licence | Instead |
|---|---|---|
| `skan` (skeleton graph analysis) | BSD-3-Clause, but needs `numba` | A small in-house graph (PLAN §1.4); revisit if performance needs it |
| `psfmodels` | GPL-3.0 | PSFWidget's own models (as in PSFWidget) |
