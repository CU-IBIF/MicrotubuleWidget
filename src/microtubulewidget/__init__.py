"""MicrotubuleWidget: resolution assessment on microtubules in fixed cells.

A companion to PSFWidget, on which it builds (docs/PLAN.md §1.4, D-01). The
package will be organised like PSFWidget: a headless core (``io``,
``profiles``, ``segment``, ``measure``, ``compare``, ``theory``,
``tracking``, ``report``, ``automation``) with a thin napari layer. See
``docs/PLAN.md`` §4. Milestone M0 provides the PSFWidget compatibility check
(:mod:`microtubulewidget.compat`), the labelled-microtubule model
(:mod:`microtubulewidget.theory`), and synthetic fields with ground truth
(:mod:`microtubulewidget.synthetic`).
"""

from microtubulewidget.__about__ import __version__

__all__ = ["__version__"]
