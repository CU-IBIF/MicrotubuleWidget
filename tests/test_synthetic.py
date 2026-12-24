"""Tests for the synthetic microtubule fields (T0.4; VV_PLAN §3 SYN-MT, SYN-DEF, SYN-PAIR).

The generator is the ground truth for the accuracy (NFR-01) and selection
(NFR-02) studies, so its widths, photon counts, defects, and determinism are
checked here.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from microtubulewidget import synthetic as syn
from microtubulewidget.theory import TubeModel, convolved_fwhm_nm, profile_fwhm

OPTICS = syn.OpticsSpec((0.6, 0.2, 0.2))
FINE = (0.05, 0.01, 0.01)


def _line_field(
    direction_deg: float = 0.0, optics: syn.OpticsSpec = OPTICS
) -> tuple[np.ndarray, syn.Filament]:
    """A straight in-focus filament through the centre of a finely sampled stack."""
    shape = (25, 121, 121)
    centre = np.array([12 * FINE[0], 60 * FINE[1], 60 * FINE[2]])
    half = 0.5 * np.array(
        [0.0, math.sin(math.radians(direction_deg)), math.cos(math.radians(direction_deg))]
    )
    (z0, y0, x0), (z1, y1, x1) = (centre - 1.1 * half).tolist(), (centre + 1.1 * half).tolist()
    filament = syn.straight_filament((z0, y0, x0), (z1, y1, x1), 1000.0)
    return syn.render_signal(shape, FINE, [filament], optics), filament


@pytest.mark.req("NFR-01")
@pytest.mark.parametrize("direction", [0.0, 30.0, 90.0])
def test_noise_free_profiles_match_ground_truth(direction: float) -> None:
    signal, _ = _line_field(direction)
    truth = syn.ground_truth(OPTICS)
    phi = math.radians(direction)
    # Lateral profile perpendicular to the filament through the centre voxel.
    t = np.linspace(-0.4, 0.4, 801)
    ys = 60 + (t * math.cos(phi)) / FINE[1]
    xs = 60 - (t * math.sin(phi)) / FINE[2]
    from scipy import ndimage

    lateral = ndimage.map_coordinates(signal[12], [ys, xs], order=3)
    axial = signal[:, 60, 60]
    z = (np.arange(signal.shape[0]) - 12) * FINE[0] * 1000
    assert profile_fwhm(t * 1000, lateral) == pytest.approx(truth.lateral_fwhm_nm, rel=2e-3)
    assert profile_fwhm(z, axial) == pytest.approx(truth.axial_fwhm_nm, rel=2e-3)


@pytest.mark.req("NFR-01")
def test_ground_truth_includes_the_tube() -> None:
    tube = TubeModel(12.5, 30.0)
    truth = syn.ground_truth(syn.OpticsSpec((0.5, 0.12, 0.12)), tube)
    assert truth.lateral_fwhm_nm == pytest.approx(convolved_fwhm_nm(120.0, tube))
    assert truth.lateral_fwhm_nm > 120.0
    assert truth.axial_fwhm_nm == pytest.approx(convolved_fwhm_nm(500.0, tube))
    thin = syn.ground_truth(syn.OpticsSpec((0.5, 0.12, 0.12)), TubeModel(0.0, 0.5))
    assert thin.lateral_fwhm_nm == pytest.approx(120.0, rel=1e-3)


def test_photons_are_conserved_and_peak_is_predicted() -> None:
    signal, filament = _line_field()
    # Conservation needs the whole PSF (± 4.5 sigma) inside the image: a short
    # line in a deeper stack.
    short = syn.straight_filament((1.5, 0.6, 0.45), (1.5, 0.6, 0.75), 1000.0)
    inside = syn.render_signal((61, 121, 121), FINE, [short], OPTICS)
    assert inside.sum() == pytest.approx(short.photons_per_um * short.length_um, rel=1e-3)
    predicted = syn.peak_photons_per_voxel(filament.photons_per_um, OPTICS, FINE)
    assert signal.max() == pytest.approx(predicted, rel=0.03)  # the tube lowers it slightly


def test_bundle_members_add_up() -> None:
    line = syn.straight_filament((0.6, 0.6, 0.1), (0.6, 0.6, 1.1), 1000.0)
    shape = (25, 121, 121)
    one = syn.render_signal(shape, FINE, [line], OPTICS)
    two = syn.render_signal(shape, FINE, [syn.make_bundle(line, 2, 0.0)], OPTICS)
    three = syn.render_signal(shape, FINE, [syn.make_bundle(line, 3, 40.0)], OPTICS)
    assert two.sum() == pytest.approx(2 * one.sum(), rel=1e-6)
    assert three.sum() == pytest.approx(3 * one.sum(), rel=1e-6)
    y = np.arange(shape[1]) * FINE[1] * 1000
    assert profile_fwhm(y, three[12, :, 60]) > profile_fwhm(y, one[12, :, 60])
    with pytest.raises(ValueError, match="two members"):
        syn.make_bundle(line, 1, 0.0)


def test_shifted_filaments_render_shifted() -> None:
    line = syn.straight_filament((0.6, 0.6, 0.3), (0.6, 0.6, 0.9), 1000.0)
    shape = (25, 121, 121)
    base = syn.render_signal(shape, FINE, [line], OPTICS)
    moved = syn.render_signal(shape, FINE, syn.shift_filaments([line], (0.0, 0.1, 0.05)), OPTICS)
    np.testing.assert_allclose(moved[:, 10:, 5:], base[:, :-10, :-5], atol=1e-9 * base.max())


def test_worm_like_chain_geometry() -> None:
    rng = np.random.default_rng(3)
    lp = 5.0
    chains = [
        syn.worm_like_chain(rng, (1.0, 5.0, 5.0), 4.0, 100.0, persistence_um=lp)
        for _ in range(300)
    ]
    assert chains[0].length_um == pytest.approx(4.0, rel=1e-9)
    assert all(c.inclination_deg < 1e-9 for c in chains)
    # 2D worm-like chain: <cos(angle between tangents s apart)> = exp(-s / (2 Lp)).
    cosines = []
    for c in chains:
        d = np.diff(c.array, axis=0)
        cosines.append(np.dot(d[0], d[-1]) / (np.linalg.norm(d[0]) * np.linalg.norm(d[-1])))
    assert np.mean(cosines) == pytest.approx(math.exp(-4.0 / (2 * lp)), abs=0.06)
    tilted = syn.worm_like_chain(rng, (1.0, 5.0, 5.0), 2.0, 1.0, inclination_deg=25.0)
    assert tilted.inclination_deg == pytest.approx(25.0)
    assert tilted.array[-1, 0] - tilted.array[0, 0] == pytest.approx(
        2.0 * math.sin(math.radians(25))
    )


def test_vertical_filament_renders() -> None:
    """A filament along z has no in-plane normal; any lateral direction is used."""
    line = syn.straight_filament((0.2, 0.6, 0.6), (1.0, 0.6, 0.6), 1000.0)
    signal = syn.render_signal((25, 121, 121), FINE, [line], OPTICS)
    assert np.isfinite(signal).all()
    assert signal.sum() > 0


@pytest.mark.req("NFR-02")
def test_defect_field_labels_and_saturation() -> None:
    field = syn.make_microtubule_field(
        np.random.default_rng(7),
        shape=(16, 160, 160),
        n_single=4,
        n_bundles=2,
        n_tilted=2,
        n_saturated=1,
    )
    labels = [f.label for f in field.filaments]
    assert labels.count("single") == 4
    assert labels.count("bundle") == 2
    assert labels.count("tilted") == 2
    assert labels.count("saturated") == 1
    assert all(f.members in (2, 3) for f in field.filaments if f.label == "bundle")
    assert all(
        20.0 <= f.inclination_deg <= 40.0 + 1e-9 for f in field.filaments if f.label == "tilted"
    )
    assert field.data.dtype == np.uint16
    assert field.saturated.any()  # the bright filament clips
    assert field.data.max() == field.camera.max_count
    # Without the saturating filament nothing clips at this SNR.
    calm = syn.make_microtubule_field(np.random.default_rng(7), shape=(16, 160, 160), n_single=4)
    assert not calm.saturated.any()


def test_target_snr_sets_the_peak() -> None:
    camera = syn.CameraSpec(background_photons=20.0, read_noise=0.0)
    field = syn.make_microtubule_field(
        np.random.default_rng(1), shape=(16, 160, 160), n_single=3, peak_snr=25.0, camera=camera
    )
    single = syn.make_microtubule_field(
        np.random.default_rng(1), shape=(16, 160, 160), n_single=1, peak_snr=25.0, camera=camera
    )
    peak = float(np.max(single.signal_photons))
    snr = peak / math.sqrt(peak + camera.background_photons)
    assert snr == pytest.approx(25.0, rel=0.08)  # the tube and voxel sampling lower the peak
    assert field.metadata["peak_snr"] == 25.0


def test_fields_are_deterministic() -> None:
    a = syn.make_microtubule_field(np.random.default_rng(11), shape=(8, 96, 96), n_single=3)
    b = syn.make_microtubule_field(np.random.default_rng(11), shape=(8, 96, 96), n_single=3)
    c = syn.make_microtubule_field(np.random.default_rng(12), shape=(8, 96, 96), n_single=3)
    assert np.array_equal(a.data, b.data)
    assert a.filaments == b.filaments
    assert not np.array_equal(a.data, c.data)


def test_camera_model() -> None:
    camera = syn.CameraSpec(background_photons=50.0, gain=2.0, offset=100.0, read_noise=3.0)
    field = syn.render_field(
        (4, 64, 64), (0.1, 0.05, 0.05), [], OPTICS, np.random.default_rng(0), camera=camera
    )
    assert field.data.mean() == pytest.approx(100 + 2 * 50, rel=0.01)
    assert field.data.std() == pytest.approx(math.sqrt(4 * 50 + 9), rel=0.05)
    np.testing.assert_allclose(field.expected_counts, 200.0)
    noiseless = syn.render_field(
        (2, 8, 8),
        (0.1, 0.05, 0.05),
        [],
        OPTICS,
        np.random.default_rng(0),
        camera=syn.CameraSpec(shot_noise=False, read_noise=0.0),
    )
    assert (noiseless.data == 110).all()


def test_pair_from_the_same_filaments() -> None:
    """SYN-PAIR: one set of filaments, a confocal-like and an SR-like PSF."""
    rng = np.random.default_rng(5)
    filaments = [syn.worm_like_chain(rng, (0.6, 2.0, 2.0), 3.0, 2000.0) for _ in range(3)]
    confocal = syn.render_field(
        (12, 96, 96), (0.12, 0.045, 0.045), filaments, syn.OpticsSpec((0.6, 0.18, 0.18)), rng
    )
    sr = syn.render_field(
        (16, 144, 144), (0.09, 0.03, 0.03), filaments, syn.OpticsSpec((0.5, 0.125, 0.125)), rng
    )
    assert confocal.filaments == sr.filaments
    ratio = confocal.truth.lateral_fwhm_nm / sr.truth.lateral_fwhm_nm
    assert ratio == pytest.approx(convolved_fwhm_nm(180.0) / convolved_fwhm_nm(125.0))
    assert 1.35 < ratio < 1.42


@pytest.mark.parametrize(
    ("factory", "message"),
    [
        (lambda: syn.OpticsSpec((0.6, 0.2, 0.25)), "equal"),
        (lambda: syn.OpticsSpec((0.0, 0.2, 0.2)), "positive"),
        (lambda: syn.CameraSpec(bit_depth=20), "bit_depth"),
        (lambda: syn.CameraSpec(gain=0.0), "gain"),
        (lambda: syn.Filament(((0.0, 0.0, 0.0),), 1.0), "two"),
        (lambda: syn.Filament(((0.0, 0.0, 0.0), (0.0, 0.0, 1.0)), -1.0), "negative"),
        (lambda: syn.Filament(((0.0, 0.0, 0.0), (0.0, 0.0, 1.0)), 1.0, members=0), "members"),
        (lambda: syn.straight_filament((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), 1.0), "differ"),
        (lambda: syn.worm_like_chain(np.random.default_rng(), (0, 0, 0), -1.0, 1.0), "positive"),
        (lambda: syn.render_signal((2, 2), FINE, [], OPTICS), "shape"),  # type: ignore[arg-type]
        (lambda: syn.render_signal((2, 2, 2), (0.0, 0.1, 0.1), [], OPTICS), "voxel"),
        (
            lambda: syn.fluorophores(
                syn.straight_filament((0, 0, 0), (0, 0, 1), 1.0), TubeModel(), 0.0
            ),
            "spacing",
        ),
    ],
)
def test_invalid_specs_are_rejected(factory: object, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        factory()  # type: ignore[operator]


@pytest.mark.req("NFR-13")
def test_optics_from_psfwidget_theory() -> None:
    from psfwidget.theory import scalar_width

    optics = syn.optics_from_theory("confocal", 488.0, 515.0, 1.40, 1.518, 1.0)
    width = scalar_width("confocal", 488.0, 515.0, 1.40, 1.518, 1.0)
    assert optics.fwhm_um == (width.axial_um, width.lateral_um, width.lateral_um)
    # METHOD.md §3: a 1 AU confocal gives a microtubule of about 180 nm.
    assert syn.ground_truth(optics).lateral_fwhm_nm == pytest.approx(180.0, abs=1.0)
