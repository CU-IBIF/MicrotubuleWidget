"""Expected microtubule widths (WP4; docs/METHOD.md §2–3).

M0 provides the labelled-microtubule model (MET-08) and the width of a
Gaussian line-spread function convolved with it, which give the ground truth
of the synthetic fields. Predicted widths from PSFWidget's theoretical PSF
(THE-01) follow in M3.
"""

from microtubulewidget.theory.tube import (
    FWHM_PER_SIGMA,
    TubeModel,
    convolved_fwhm_nm,
    corrected_fwhm_nm,
    expected_width_um,
    profile_fwhm,
)

__all__ = [
    "FWHM_PER_SIGMA",
    "TubeModel",
    "convolved_fwhm_nm",
    "corrected_fwhm_nm",
    "expected_width_um",
    "profile_fwhm",
]
