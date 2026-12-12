"""MicrotubuleWidget: resolution assessment on microtubules in fixed cells.

A companion to PSFWidget, on which it builds (docs/PLAN.md §1.4, D-01). It
segments microtubules in 3D confocal and super-resolution stacks, measures the
widths of single, isolated, unsaturated filaments, compares imaging modes and
instruments, and keeps the results in a database for tracking over time.

Start with :mod:`microtubulewidget.api`: ``analyze_file`` and ``analyze_pair``
analyse files in one call, and the session classes do it step by step. The
headless core is organised like PSFWidget's: ``acquisition`` and ``profiles``
(import), ``segment`` and ``measure`` (widths), ``theory`` (predicted widths),
``compare`` (modalities), ``tracking`` (database and control charts),
``report`` and ``export``, ``automation`` and ``glp``; ``napari`` holds the
plugin, whose logic is in its Qt-free session modules.
"""

from microtubulewidget.__about__ import __version__

__all__ = ["__version__"]
