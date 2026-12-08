"""napari reader: open cell stacks by drag and drop or *File → Open* (IMP-10).

Files are read with PSFWidget's readers (IMP-01). Each channel of the first
series becomes an image layer, scaled to the voxel size and named and
coloured by its role (IMP-03): tubulin green, nucleus blue, actin magenta.
When the analysis widget arrives (M5) the reader will load the file there,
as PSFWidget's reader does, asking for the series when there are several.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

EXTENSIONS = (".nd2", ".lif", ".czi", ".tif", ".tiff")
"""Suffixes the reader claims; ``.ome.tif`` ends in ``.tif``."""
COLORMAPS = {"tubulin": "green", "nucleus": "blue", "actin": "magenta"}
OTHER_COLORMAP = "gray"

LayerData = tuple[Any, ...]


def claims(path: Any) -> bool:
    """Return whether the reader reads ``path`` (lists of paths are declined)."""
    return isinstance(path, (str, Path)) and str(path).lower().endswith(EXTENSIONS)


def get_reader(path: Any) -> Callable[[Any], list[LayerData]] | None:
    """Return the reader for ``path``, or ``None`` if it is not a supported file."""
    return read if claims(path) else None


def _contrast(data: Any) -> tuple[float, float]:
    sample = np.asarray(data)[:: max(1, data.shape[0] // 8)]
    low, high = (float(v) for v in np.percentile(sample, (0.1, 99.9)))
    return (low, high if high > low else low + 1.0)


def read(path: Any, series: int = 0) -> list[LayerData]:
    """Return the channels of ``path`` as napari image layer data."""
    from psfwidget.io import read_stack

    from microtubulewidget.acquisition import ChannelRoleError, assign_roles

    stack = read_stack(path, series=series, compute_hash=False)
    try:
        roles = assign_roles(stack.metadata)
        role_of = {
            a.index: a.role for a in (roles.tubulin, roles.nucleus, roles.actin) if a is not None
        }
    except ChannelRoleError:
        role_of = {}
    md = stack.metadata
    voxel = (md.voxel_z_um, md.voxel_y_um, md.voxel_x_um)
    scale = None if any(v is None for v in voxel) else tuple(float(v.value) for v in voxel)  # type: ignore[union-attr]
    stem = Path(path).name
    layers: list[LayerData] = []
    for channel in stack.metadata.channels:
        data = stack.channel(channel.index)
        role = role_of.get(channel.index)
        label = channel.name.value if channel.name is not None else f"channel {channel.index}"
        meta: dict[str, Any] = {
            "name": f"{stem} {label}" + (f" ({role})" if role else ""),
            "colormap": COLORMAPS.get(role or "", OTHER_COLORMAP),
            "contrast_limits": _contrast(data),
            "blending": "additive",
            "metadata": {
                "path": str(path),
                "series": series,
                "channel": channel.index,
                "role": role,
            },
        }
        if scale is not None:
            meta["scale"] = scale
        layers.append((data, meta, "image"))
    return layers


__all__ = ["EXTENSIONS", "claims", "get_reader", "read"]
