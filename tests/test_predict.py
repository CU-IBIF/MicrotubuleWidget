"""Tests for predicted widths (THE-01, THE-02)."""

from __future__ import annotations

import math
from typing import Any

import pytest
from psfwidget.io import AcquisitionMetadata, ChannelMetadata, Modality, Sourced
from psfwidget.theory import channel_theory

from microtubulewidget.theory import TubeModel, convolved_fwhm_nm, profile_fwhm
from microtubulewidget.theory.predict import gaussian_prediction, predict_width


def theory(
    modality: Modality = Modality.CONFOCAL, pinhole: float = 1.0, enhancement: str | None = None
) -> Any:
    metadata = AcquisitionMetadata(
        numerical_aperture=Sourced(1.4),
        immersion_ri=Sourced(1.518),
        modality=Sourced(modality),
        resolution_enhancement=None if enhancement is None else Sourced(enhancement),
        channels=(
            ChannelMetadata(
                0,
                excitation_nm=Sourced(488.0),
                emission_nm=Sourced(515.0),
                pinhole_airy=Sourced(pinhole),
            ),
        ),
    )
    return channel_theory(metadata.channels[0], metadata)


@pytest.mark.req("THE-01")
def test_confocal_prediction() -> None:
    t = theory()
    p = predict_width(t)
    # The rendered PSF agrees with PSFWidget's widths (METHOD §3: 176 × 397 nm).
    assert p.psf_lateral_nm == pytest.approx(1000 * t.lateral_um, rel=0.01)
    assert p.psf_axial_nm == pytest.approx(1000 * t.axial_um, rel=0.01)
    # A line integrates the PSF: narrower laterally, wider axially.
    assert p.lsf_lateral_nm < p.psf_lateral_nm
    assert p.lsf_axial_nm > p.psf_axial_nm
    assert p.lsf_lateral_nm == pytest.approx(167.5, abs=1.0)
    assert p.lsf_axial_nm == pytest.approx(424.2, abs=2.0)
    # The tube widens the LSF, about as a Gaussian of that width would be widened.
    assert p.lateral_nm > p.lsf_lateral_nm
    assert p.lateral_nm == pytest.approx(convolved_fwhm_nm(p.lsf_lateral_nm), rel=0.01)
    assert p.axial_nm == pytest.approx(convolved_fwhm_nm(p.lsf_axial_nm), rel=0.01)
    assert p.model.startswith("scalar")
    assert p.model.endswith("LSF ⊗ tube")
    # Profiles peak at 1 and have the reported widths.
    lateral = profile_fwhm(p.lateral_profile.position_um, p.lateral_profile.value)
    assert 1000 * lateral == pytest.approx(p.lateral_nm)
    assert max(p.axial_profile.value) == pytest.approx(1.0)
    record = p.as_dict()
    assert record["tube_outer_nm"] == 30.0
    assert record["lateral_nm"] == p.lateral_nm


@pytest.mark.req("THE-01", "MET-08")
def test_tube_size_and_pinhole() -> None:
    t = theory()
    tiny = predict_width(t, TubeModel(0.0, 1.0))
    assert tiny.lateral_nm == pytest.approx(tiny.lsf_lateral_nm, rel=1e-3)
    assert tiny.axial_nm == pytest.approx(tiny.lsf_axial_nm, rel=1e-3)
    big = predict_width(t, TubeModel(20.0, 50.0))
    assert big.lateral_nm > predict_width(t).lateral_nm
    closed = predict_width(theory(pinhole=0.6))
    assert closed.lateral_nm < predict_width(t).lateral_nm
    disk = predict_width(theory(Modality.SPINNING_DISK, 1.9))
    assert disk.axial_nm > predict_width(t).axial_nm


@pytest.mark.req("THE-01")
def test_image_scanning_prediction() -> None:
    t = theory(enhancement="Airyscan")
    assert t.ism_lateral_um is not None
    p = predict_width(t)
    assert p.model == "ISM (Gaussian LSF) ⊗ tube"
    assert p.psf_lateral_nm == pytest.approx(1000 * t.ism_lateral_um)
    assert p.lateral_nm < predict_width(theory()).lateral_nm
    assert any("image-scanning" in n for n in p.notes)
    improvement = predict_width(theory()).lateral_nm / p.lateral_nm
    assert 1.2 < improvement < 1.5  # METHOD §3: about 1.4 ideally


@pytest.mark.req("THE-02", "THE-03")
def test_gaussian_prediction_and_ratios() -> None:
    p = gaussian_prediction(0.6, 0.2)
    assert p.lateral_nm == pytest.approx(convolved_fwhm_nm(200.0))
    assert p.lsf_lateral_nm == pytest.approx(200.0)
    lateral, axial = p.ratios(1.1 * p.lateral_nm, p.axial_nm)
    assert lateral == pytest.approx(1.1)
    assert axial == pytest.approx(1.0)
    assert math.isclose(
        profile_fwhm(p.lateral_profile.position_um, p.lateral_profile.value) * 1000,
        p.lateral_nm,
        rel_tol=0.01,
    )
