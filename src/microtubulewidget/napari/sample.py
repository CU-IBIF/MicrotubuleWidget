"""Sample data for napari: a synthetic microtubule field with known widths (UI-06)."""

from __future__ import annotations

from typing import Any

import numpy as np

from microtubulewidget.synthetic import make_microtubule_field


def microtubule_field(seed: int = 3) -> list[tuple[Any, dict[str, Any], str]]:
    """Return a synthetic confocal field of 14 microtubules as napari layer data."""
    field = make_microtubule_field(np.random.default_rng(seed), n_single=14, n_bundles=2)
    return [
        (
            field.data,
            {
                "name": "synthetic microtubules",
                "scale": tuple(float(v) for v in field.voxel_size_um),
                "colormap": "green",
                "metadata": {
                    "source": "microtubulewidget.synthetic",
                    "note": "14 single microtubules and 2 bundles; widths known (SYN-MT)",
                },
            },
            "image",
        )
    ]


__all__ = ["microtubule_field"]
