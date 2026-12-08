"""Tests for the napari reader (IMP-10); napari itself is not needed."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import tifffile

from microtubulewidget.napari.reader import claims, get_reader, read

MANIFEST = Path(__file__).resolve().parents[1] / "src/microtubulewidget/napari/napari.yaml"


@pytest.mark.req("IMP-10", "IMP-01")
def test_reader_returns_role_layers(tmp_path: Path) -> None:
    rng = np.random.default_rng(0)
    data = rng.poisson(100, (4, 2, 32, 32)).astype(np.uint16)
    path = tmp_path / "cells.tif"
    tifffile.imwrite(
        path,
        data,
        imagej=True,
        resolution=(1 / 0.05, 1 / 0.05),
        metadata={"spacing": 0.13, "unit": "um", "axes": "ZCYX"},
    )
    reader = get_reader(str(path))
    assert reader is read
    layers = read(str(path))
    assert len(layers) == 2
    for array, meta, kind in layers:
        assert kind == "image"
        assert array.shape == (4, 32, 32)
        assert meta["scale"] == pytest.approx((0.13, 0.05, 0.05))
        low, high = meta["contrast_limits"]
        assert high > low
    # No channel names or wavelengths in the file: no roles, grey layers.
    assert [meta["metadata"]["role"] for _, meta, _ in layers] == [None, None]
    assert [meta["colormap"] for _, meta, _ in layers] == ["gray", "gray"]
    assert [meta["name"] for _, meta, _ in layers] == [
        "cells.tif channel 0",
        "cells.tif channel 1",
    ]


@pytest.mark.req("IMP-10")
def test_reader_claims() -> None:
    for name in ("a.nd2", "a.CZI", "a.lif", "a.ome.tif", "a.tiff"):
        assert claims(name)
        assert get_reader(Path(name)) is read
    assert get_reader("a.png") is None
    assert get_reader(["a.tif", "b.tif"]) is None
    text = MANIFEST.read_text(encoding="utf-8")
    assert "microtubulewidget.napari.reader:get_reader" in text
    for pattern in ("*.nd2", "*.lif", "*.czi", "*.tif", "*.tiff"):
        assert pattern in text
