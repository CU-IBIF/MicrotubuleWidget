"""Skeleton graph and segments (SEG-02, SEG-03).

The mask is skeletonised and short spurs (side branches from a ragged mask
edge, at most ``spur_px`` long) are pruned. Skeleton pixels with three or
more branches (:func:`crossing_number`) are junctions: branch points and
crossings. Skeleton pixels within the trim radius of a junction are removed,
which splits the skeleton into simple paths: the segments. Each is ordered
from one end to the other.

``labels`` marks every remaining skeleton pixel with its segment number and
junction-zone skeleton pixels with :data:`JUNCTION`; the selection stage uses
it to find neighbouring filaments (SEG-06).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage
from skimage.morphology import skeletonize

JUNCTION = -1
"""Label of skeleton pixels in junction zones."""

_NEIGHBOURS = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]


@dataclass(frozen=True)
class SkeletonGraph:
    """Segments of a skeleton, with the label image."""

    skeleton: NDArray[np.bool_]
    junctions: NDArray[np.bool_]
    labels: NDArray[np.int64]
    """Segment number (1, 2, …) per skeleton pixel, including the junction-zone pixels on
    a segment's branch; JUNCTION at junctions and on branches without a segment; 0 elsewhere."""
    segments: tuple[NDArray[np.int64], ...]
    """Ordered ``(n, 2)`` pixels ``(y, x)`` per segment; segment i has label i + 1."""


def _order_path(pixels: NDArray[np.int64]) -> NDArray[np.int64]:
    """Order the pixels of a thin path from one end to the other."""
    remaining = {(int(y), int(x)) for y, x in pixels}

    def neighbours(p: tuple[int, int]) -> list[tuple[int, int]]:
        return [
            (p[0] + dy, p[1] + dx) for dy, dx in _NEIGHBOURS if (p[0] + dy, p[1] + dx) in remaining
        ]

    ends = [p for p in remaining if len(neighbours(p)) <= 1]
    start = min(ends) if ends else min(remaining)
    path = [start]
    remaining.discard(start)
    while True:
        options = neighbours(path[-1])
        if not options:
            break
        # Prefer edge neighbours, so corner pixels of a staircase are not skipped.
        options.sort(key=lambda q: (abs(q[0] - path[-1][0]) + abs(q[1] - path[-1][1]), q))
        path.append(options[0])
        remaining.discard(options[0])
    return np.asarray(path, dtype=np.int64)


_RING = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)]


def crossing_number(skeleton: NDArray[np.bool_]) -> NDArray[np.int64]:
    """Return the number of separate branches leaving each skeleton pixel.

    Counts the 0 → 1 transitions around the eight neighbours in circular
    order: 1 at an end, 2 along a path (including staircase corners, which a
    plain neighbour count would take for branch points), 3 or more at a
    junction. 0 elsewhere.
    """
    padded = np.pad(skeleton, 1).astype(np.int64)
    height, width = skeleton.shape
    ring = [padded[1 + dy : 1 + dy + height, 1 + dx : 1 + dx + width] for dy, dx in _RING]
    transitions = sum((1 - ring[i]) * ring[(i + 1) % 8] for i in range(8))
    return np.where(skeleton, transitions, 0)


def prune_spurs(skeleton: NDArray[np.bool_], spur_px: int, rounds: int = 3) -> NDArray[np.bool_]:
    """Remove end branches of at most ``spur_px`` pixels that end at a junction.

    Isolated short paths (no junction) are kept; whether they are long enough
    is decided later. Repeated up to ``rounds`` times, as removing one spur can
    turn a junction into a plain path pixel and expose another.
    """
    skel = skeleton.copy()
    for _ in range(rounds):
        branches = crossing_number(skel)
        junction = skel & (branches >= 3)
        changed = False
        for y, x in np.argwhere(skel & (branches == 1)):
            branch = [(int(y), int(x))]
            seen = {branch[0]}
            reached_junction = False
            while len(branch) <= spur_px:
                cy, cx = branch[-1]
                nxt = [
                    (cy + dy, cx + dx)
                    for dy, dx in _NEIGHBOURS
                    if 0 <= cy + dy < skel.shape[0]
                    and 0 <= cx + dx < skel.shape[1]
                    and skel[cy + dy, cx + dx]
                    and (cy + dy, cx + dx) not in seen
                ]
                if not nxt:
                    break
                if any(junction[q] for q in nxt):
                    reached_junction = True
                    break
                if len(nxt) > 1:
                    break
                branch.append(nxt[0])
                seen.add(nxt[0])
            if reached_junction and len(branch) <= spur_px:
                for q in branch:
                    skel[q] = False
                changed = True
        if not changed:
            break
    return skel


def skeleton_graph(
    mask: NDArray[np.bool_],
    trim_radius_px: float,
    *,
    spur_px: int = 0,
    stub_px: int = -1,
    min_pixels: int = 2,
) -> SkeletonGraph:
    """Return the segments of a 2D mask.

    Parameters
    ----------
    mask
        Filament mask ``(y, x)``.
    trim_radius_px
        Skeleton pixels within this distance of a junction are removed (SEG-03).
    spur_px
        End branches of at most this many pixels that end at a junction are pruned.
    stub_px
        Pruned branches longer than this stay in ``labels`` as :data:`JUNCTION`
        (another filament's end); ``-1`` for none.
    min_pixels
        Segments with fewer pixels are dropped.
    """
    raw = skeletonize(np.asarray(mask, dtype=np.bool_))  # type: ignore[no-untyped-call]
    skeleton: NDArray[np.bool_] = np.asarray(raw, dtype=np.bool_)
    full = skeleton
    if spur_px > 0:
        skeleton = prune_spurs(skeleton, spur_px)
    junctions = skeleton & (crossing_number(skeleton) >= 3)
    if junctions.any():
        zone = ndimage.distance_transform_edt(~junctions) <= trim_radius_px
    else:
        zone = np.zeros(skeleton.shape, dtype=np.bool_)
    trimmed = skeleton & ~zone
    components, n = ndimage.label(trimmed, structure=np.ones((3, 3)))
    labels = np.zeros(mask.shape, dtype=np.int64)
    labels[skeleton & zone] = JUNCTION
    segments: list[NDArray[np.int64]] = []
    for index in range(1, n + 1):
        pixels = np.argwhere(components == index)
        if len(pixels) < min_pixels:
            labels[components == index] = JUNCTION  # too short to measure, but still a filament
            continue
        path = _order_path(pixels)
        segments.append(path)
        labels[path[:, 0], path[:, 1]] = len(segments)
        # Spur pixels the walk did not take belong to the same filament.
        leftover = (components == index) & (labels == 0)
        labels[leftover] = len(segments)
    _assign_zone_pixels(skeleton, junctions, labels)
    if stub_px >= 0:
        # Pruned branches longer than stub_px are the ends of other filaments that
        # stop near this one: they leave the graph but still mark a filament.
        pruned, count = ndimage.label(full & ~skeleton, structure=np.ones((3, 3)))
        if count:
            sizes = np.bincount(pruned.ravel())
            labels[(pruned > 0) & (sizes[pruned] > stub_px)] = JUNCTION
    return SkeletonGraph(skeleton, junctions, labels, tuple(segments))


def _assign_zone_pixels(
    skeleton: NDArray[np.bool_], junctions: NDArray[np.bool_], labels: NDArray[np.int64]
) -> None:
    """Give junction-zone pixels the label of the segment on the same branch.

    The skeleton is split into branches at the junctions (widened by one pixel
    so that arms meeting diagonally stay apart). Zone pixels of a branch that
    holds a segment are the continuation of that segment's filament, so they
    take its label; the junctions themselves, and branches without a segment,
    keep :data:`JUNCTION`. A segment's own path into a junction zone is then
    not mistaken for another filament (SEG-06).
    """
    core = ndimage.binary_dilation(junctions, structure=np.ones((3, 3), dtype=np.bool_))
    branches, count = ndimage.label(skeleton & ~core, structure=np.ones((3, 3)))
    if count == 0:
        return
    zone = (labels == JUNCTION) & (branches > 0)
    owned = labels > 0
    for branch in range(1, count + 1):
        members = branches == branch
        values = labels[members & owned]
        if values.size == 0:
            continue
        owner = np.bincount(values).argmax()
        labels[members & zone] = owner


__all__ = ["JUNCTION", "SkeletonGraph", "crossing_number", "prune_spurs", "skeleton_graph"]
