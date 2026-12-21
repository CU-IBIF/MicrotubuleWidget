"""Filament segmentation and segment selection (WP2).

Requirements: SEG-01 to SEG-14. Microtubules in flat, spread cells lie in a
thin layer near the coverslip, and the PSF is about three times longer in z
than laterally, so filaments are found on a smoothed focus projection of the
stack with a 2D Hessian ridge filter (:mod:`.ridge`), skeletonised and split
into segments at junctions (:mod:`.graph`), and given smooth centrelines
(:mod:`.centreline`). Each station's height is then found from its own axial
profile (:mod:`microtubulewidget.measure`), which also measures tilt.
"""

from microtubulewidget.segment.centreline import Centreline, fit_centreline
from microtubulewidget.segment.detectors import DETECTORS, line_response
from microtubulewidget.segment.graph import SkeletonGraph, skeleton_graph
from microtubulewidget.segment.ridge import RidgeResult, find_filaments

__all__ = [
    "DETECTORS",
    "Centreline",
    "RidgeResult",
    "SkeletonGraph",
    "find_filaments",
    "fit_centreline",
    "line_response",
    "skeleton_graph",
]
