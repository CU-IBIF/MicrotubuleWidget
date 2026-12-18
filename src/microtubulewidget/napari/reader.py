"""napari reader: open cell stacks by drag and drop or *File → Open* (IMP-10).

Dropping an ND2, LIF, CZI, or TIFF file onto napari opens the microtubule
analysis widget (docking it if needed) and loads the file there, asking for
the series when the file holds several (IMP-02). The widget adds the image
layers itself, so the reader returns napari's "nothing more to add" value,
``[(None,)]``.

Without a viewer (napari used from a script with no window), the reader
returns the channels of the first series as image layers, read with
PSFWidget's readers (IMP-01), scaled to the voxel size, and named and
coloured by role (IMP-03): tubulin green, nucleus blue, actin magenta.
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
PLUGIN = "microtubulewidget"
WIDGET = "Microtubule analysis"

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
    """Load ``path`` into the analysis widget of the current viewer, or return its layers."""
    try:
        import napari
    except ImportError:  # pragma: no cover - napari calls this reader
        return layers(path, series)
    viewer = napari.current_viewer()
    if viewer is None or getattr(viewer, "window", None) is None:
        return layers(path, series)
    from microtubulewidget.napari._common import guard_layers

    guard_layers()  # DEF-01
    _, widget = viewer.window.add_plugin_dock_widget(PLUGIN, WIDGET)
    widget.load_path(str(path))
    return [(None,)]


def layers(path: Any, series: int = 0) -> list[LayerData]:
    """Return the channels of ``path`` as napari image layer data."""
    from psfwidget.io import UnsupportedFileError, read_stack

    from microtubulewidget.acquisition import ChannelRoleError, assign_roles, explain_read_error

    try:
        stack = read_stack(path, series=series, compute_hash=False)
    except UnsupportedFileError as exc:
        raise UnsupportedFileError(explain_read_error(str(exc))) from exc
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
