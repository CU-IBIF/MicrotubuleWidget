"""Tests for channel roles, processing state, raw links, and nucleus masks
(IMP-03, IMP-05, IMP-06, IMP-07, SEG-11)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from psfwidget.io import AcquisitionMetadata, ChannelMetadata, Modality, Sourced

from microtubulewidget.acquisition import (
    ChannelRoleError,
    analysis_problems,
    apply_role_emission,
    assign_roles,
    metadata_summary,
    processing_state,
    raw_saturated_voxels,
    saturation_note,
)
from microtubulewidget.profiles import MicrotubuleProfile, load_microtubule_profile
from microtubulewidget.segment.masks import nucleus_mask
from test_profiles import INSTRUMENT, PROFILE


def channel(
    index: int,
    *,
    name: str | None = None,
    emission: float | None = None,
    excitation: float | None = None,
    preset: str | None = None,
    source: Any = "file",
) -> ChannelMetadata:
    return ChannelMetadata(
        index=index,
        name=None if name is None else Sourced(name),
        emission_nm=None if emission is None else Sourced(emission, source),
        excitation_nm=None if excitation is None else Sourced(excitation),
        preset_id=None if preset is None else Sourced(preset, "profile"),
    )


def metadata(*channels: ChannelMetadata, enhancement: str | None = None) -> AcquisitionMetadata:
    return AcquisitionMetadata(
        channels=channels,
        modality=Sourced(Modality.CONFOCAL),
        resolution_enhancement=None if enhancement is None else Sourced(enhancement),
    )


@pytest.fixture
def profile(tmp_path: Path) -> MicrotubuleProfile:
    (tmp_path / "scope.toml").write_text(INSTRUMENT, encoding="utf-8")
    (tmp_path / "mt.toml").write_text(PROFILE, encoding="utf-8")
    return load_microtubule_profile(tmp_path / "mt.toml")


CELLS = metadata(
    channel(0, name="DAPI", emission=461.0, excitation=405.0),
    channel(1, name="Alexa 488", emission=520.0, excitation=488.0),
    channel(2, name="Texas Red", emission=615.0, excitation=561.0),
)


@pytest.mark.req("IMP-03")
def test_roles_without_profile() -> None:
    roles = assign_roles(CELLS)
    assert (roles.tubulin.index, roles.tubulin.source) == (1, "emission")
    assert (roles.nucleus.index, roles.nucleus.source) == (0, "emission")  # type: ignore[union-attr]
    assert (roles.actin.index, roles.actin.source) == (2, "emission")  # type: ignore[union-attr]
    assert roles.as_dict()["tubulin"] == {"channel": 1, "source": "emission", "note": "500–540 nm"}
    single = assign_roles(metadata(channel(0)))
    assert (single.tubulin.source, single.nucleus) == ("only channel", None)
    by_name = assign_roles(metadata(channel(0, name="DAPI"), channel(1, name="Tubulin-BODIPY")))
    assert (by_name.tubulin.index, by_name.tubulin.source) == (1, "name")
    assert by_name.nucleus.index == 0  # type: ignore[union-attr]
    user = assign_roles(CELLS, tubulin=2, nucleus=None)
    assert (user.tubulin.index, user.tubulin.source) == (2, "user")
    assert user.actin is None  # its emission channel is taken


@pytest.mark.req("IMP-03")
def test_role_errors() -> None:
    with pytest.raises(ChannelRoleError, match="does not exist"):
        assign_roles(CELLS, tubulin=5)
    with pytest.raises(ChannelRoleError, match="cannot tell the tubulin channel"):
        assign_roles(metadata(channel(0), channel(1)))
    with pytest.raises(ChannelRoleError, match="share channel"):
        assign_roles(CELLS, tubulin=1, nucleus=1)


@pytest.mark.req("IMP-03")
def test_roles_from_profile(profile: MicrotubuleProfile) -> None:
    # Presets assigned by PSFWidget from the file.
    preset = metadata(
        channel(0, preset="blue", emission=430.0),
        channel(1, preset="green", emission=515.0),
        channel(2, preset="orange", emission=580.0),
    )
    roles = assign_roles(preset, profile)
    assert (roles.tubulin.index, roles.tubulin.source) == (1, "profile")
    assert roles.nucleus.index == 0  # type: ignore[union-attr]
    assert roles.actin is None  # no profile role; 580 nm (bead dye) is not actin's band
    # No preset (values entered by the user): the preset's match rule decides.
    roles = assign_roles(CELLS, profile)
    assert roles.tubulin.index == 1
    assert roles.tubulin.source == "profile"
    # The tubulin role matches nothing.
    with pytest.raises(ChannelRoleError, match="no channel matches"):
        assign_roles(metadata(channel(0, excitation=640.0)), profile)
    # Two channels match a role.
    twice = metadata(channel(0, preset="green"), channel(1, preset="green"))
    with pytest.raises(ChannelRoleError, match="matches channels"):
        assign_roles(twice, profile)


@pytest.mark.req("IMP-03", "IMP-06")
def test_role_emission_replaces_bead_dye(profile: MicrotubuleProfile) -> None:
    bead = metadata(
        channel(0, emission=430.0, excitation=405.0), channel(1, emission=530.0, excitation=488.0)
    )
    roles = assign_roles(bead, profile)
    updated = apply_role_emission(bead, roles, profile)
    emission = updated.channels[1].emission_nm
    assert emission is not None
    assert (emission.value, emission.source) == (515.0, "profile")
    assert "tubulin" in emission.note
    assert updated.channels[0].emission_nm == bead.channels[0].emission_nm  # no role emission
    user = metadata(
        channel(0, excitation=405.0), channel(1, emission=525.0, excitation=488.0, source="user")
    )
    kept = apply_role_emission(user, assign_roles(user, profile), profile)
    assert kept.channels[1].emission_nm.value == 525.0  # type: ignore[union-attr]
    assert apply_role_emission(bead, roles, None) is bead
    summary = metadata_summary(updated)
    assert summary["channels"][1]["emission_nm"]["source"] == "profile"
    assert summary["modality"]["value"] == "confocal"


@pytest.mark.req("IMP-05")
def test_processing_state(profile: MicrotubuleProfile) -> None:
    raw = metadata(channel(0))
    sr = metadata(channel(0), enhancement="Airyscan")
    other = metadata(channel(0), enhancement="NSPARC SR")

    state, warnings = processing_state(raw, profile)
    assert (state.id, state.source, state.is_raw, warnings) == ("raw", "profile", True, [])
    state, warnings = processing_state(sr, profile)
    assert (state.id, state.source, state.raw_required) == ("sr", "profile", True)
    assert not state.is_raw
    state, warnings = processing_state(other, profile)
    assert (state.id, state.source) == ("unknown", "unknown")
    assert "unknown" in warnings[0]
    state, _ = processing_state(other, None)
    assert state.id == "unknown"
    state, warnings = processing_state(raw, None)
    assert (state.id, state.source, warnings) == ("raw", "file", [])
    # The user's choice wins: a profile id, "raw", or a description.
    state, _ = processing_state(other, profile, "sr")
    assert (state.id, state.source) == ("sr", "user")
    state, _ = processing_state(other, profile, "raw")
    assert (state.id, state.is_raw, state.raw_required) == ("raw", True, False)
    state, _ = processing_state(other, None, "NIS deconvolution, 20 iterations")
    assert (state.description, state.raw_required) == ("NIS deconvolution, 20 iterations", True)
    assert state.as_dict()["source"] == "user"


@pytest.mark.req("IMP-07")
def test_raw_link(profile: MicrotubuleProfile) -> None:
    raw = np.zeros((2, 3, 4), dtype=np.uint16)
    raw[1, 2, 3] = 4095
    voxels = raw_saturated_voxels(raw, (2, 3, 4), 4095.0)
    assert voxels.sum() == 1
    assert voxels[1, 2, 3]
    with pytest.raises(ValueError, match="does not match"):
        raw_saturated_voxels(raw, (2, 3, 5), 4095.0)
    with pytest.raises(ValueError, match="floating-point"):
        raw_saturated_voxels(raw, (2, 3, 4), None)
    sr, _ = processing_state(metadata(channel(0), enhancement="Airyscan"), profile)
    unprocessed, _ = processing_state(metadata(channel(0)), profile)
    assert "processed data" in (saturation_note(sr, raw_linked=False) or "")
    assert saturation_note(sr, raw_linked=True) is None
    assert saturation_note(unprocessed, raw_linked=False) is None


@pytest.mark.req("IMP-06")
def test_analysis_problems_concern_the_measured_channel() -> None:
    problems = [
        "missing numerical_aperture",
        "missing emission_nm for channel 0 (DAPI)",
        "missing emission_nm for channel 1",
        "missing emission_nm for channel 10",
    ]
    assert analysis_problems(problems, 1) == problems[:1] + problems[2:3]
    assert analysis_problems(problems, 10) == [problems[0], problems[3]]


@pytest.mark.req("SEG-11")
def test_nucleus_mask() -> None:
    rng = np.random.default_rng(0)
    yy, xx = np.mgrid[:200, :200]
    nucleus = (yy - 100) ** 2 + (xx - 100) ** 2 < 40**2
    speck = (yy - 20) ** 2 + (xx - 20) ** 2 < 3**2  # 0.3 µm², too small
    image = 200 + 2000 * (nucleus | speck) + rng.normal(0, 20, (200, 200))
    volume = np.stack([image * 0.5, image])
    mask = nucleus_mask(volume, 0.1, margin_um=1.0)
    assert mask[100, 100]
    assert mask[100, 100 + 40 + 9]  # within the 1 µm margin
    assert not mask[100, 100 + 40 + 12]
    assert not mask[20, 20]
    assert not nucleus_mask(np.full((2, 10, 10), 5.0), 0.1).any()
    no_margin = nucleus_mask(image, 0.1, margin_um=0)
    assert no_margin.sum() < mask.sum()
    with pytest.raises(ValueError, match="positive"):
        nucleus_mask(volume, 0.0)


@pytest.mark.req("SEG-11")
def test_region_mask() -> None:
    from microtubulewidget.segment.masks import region_mask

    square = [[10, 10], [10, 30], [30, 30], [30, 10]]
    mask = region_mask((50, 60), [square, [[0, 0], [5, 5]]])  # a line is ignored
    assert mask[20, 20]
    assert not mask[40, 40]
    assert not mask[2, 2]
    assert 300 < mask.sum() < 500
    assert not region_mask((5, 5), []).any()
    with pytest.raises(ValueError, match="vertices"):
        region_mask((5, 5), [[[0, 0, 0], [1, 1, 1], [2, 0, 0]]])


class _RawAiryscanScene:
    """A czifile scene with an H (phase) axis, as ZEN writes raw Airyscan files."""

    name = "raw Airyscan"
    dtype = np.dtype(np.uint8)

    def __init__(self, sizes: dict[str, int], data: np.ndarray) -> None:
        self.sizes, self._data = sizes, data

    @property
    def dims(self) -> tuple[str, ...]:
        return tuple(self.sizes)

    @property
    def start(self) -> tuple[int, ...]:
        return tuple(0 for _ in self.sizes)

    def __call__(self, **selection: int) -> _RawAiryscanScene:
        index = tuple(selection.get(axis, slice(None)) for axis in self.sizes)
        sizes = {axis: n for axis, n in self.sizes.items() if axis not in selection}
        return _RawAiryscanScene(sizes, self._data[index])

    def asarray(self) -> np.ndarray:
        return self._data


@pytest.mark.req("IMP-01")
def test_raw_airyscan_file_opens_at_phase_h1(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from microtubulewidget.cli import _read, build_parser

    data = np.arange(4 * 3 * 2 * 4 * 5, dtype=np.uint8).reshape(4, 3, 2, 4, 5)
    scene = _RawAiryscanScene({"H": 4, "C": 3, "Z": 2, "Y": 4, "X": 5}, data)

    class RawFile:
        xml_element = None

        def __init__(self, _path: object) -> None:
            self.scenes = {0: scene}

        def __enter__(self) -> RawFile:
            return self

        def __exit__(self, *_: object) -> None:
            pass

    monkeypatch.setattr("czifile.CziFile", RawFile)
    path = tmp_path / "raw.czi"
    path.write_bytes(b"CZI")
    args = build_parser().parse_args(["info", str(path), "--no-hash"])
    stack = _read(args.path, 0, args, None)
    assert stack.shape == (3, 2, 4, 5)
    np.testing.assert_array_equal(stack.channel(2), data[0, 2])
    assert any("only H1 was read" in w for w in stack.metadata.warnings)
