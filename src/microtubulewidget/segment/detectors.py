"""Line detectors for the focus projection (SEG-01).

Each detector turns the background-subtracted projection into a *line
response*: high on bright, line-like structures of about the expected width,
low elsewhere. The response is then thresholded in the same way whatever the
detector (median + k robust SD, optionally with hysteresis), so the threshold
setting ``threshold_k`` means the same for all of them. The detectors differ
in how well they find dim filaments, follow filaments through crossings, and
reject noise and blobs:

``hessian``
    Largest scale-normalised ``−σ² λ_min`` of the Hessian over the scales (the
    default; Steger's ridge measure). Fast and unbiased in width.
``frangi``
    Frangi vesselness: Hessian eigenvalues weighted against blobs (both
    eigenvalues large) and flat background. Suppresses spots and nuclei edges
    but weakens responses at crossings.
``sato``
    Sato line filter: the Hessian eigenvalue response, smoothed over the scales.
    Similar to ``hessian`` and slightly more tolerant of curvature.
``meijering``
    Meijering neuriteness: a modified Hessian tuned for long, thin, faint lines.
    Often finds the dimmest filaments, at the cost of more false positives.
``oriented``
    A bank of elongated, oriented second-derivative filters (12 directions):
    across the line a second derivative of a Gaussian of the expected width,
    along it a Gaussian ``line_elongation`` times longer. Averaging along the
    line raises the signal-to-noise ratio of dim, straight filaments most.
``tophat``
    White top-hat (the image minus its opening by a disc twice the expected
    width), smoothed at the expected width. Intensity-based rather than
    curvature-based: keeps faint filaments whole where the Hessian response
    breaks up, but also keeps small bright spots.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage, signal

DETECTORS: dict[str, str] = {
    "hessian": "Hessian ridge (default; fast, unbiased)",
    "frangi": "Frangi vesselness (rejects spots and blobs)",
    "sato": "Sato line filter (tolerates curvature)",
    "meijering": "Meijering neuriteness (dim, thin lines)",
    "oriented": "Oriented elongated filters (dim, straight lines)",
    "tophat": "Top-hat intensity (keeps faint lines whole)",
}
"""Line detectors by name, with a one-line description (SEG-01)."""

ORIENTATIONS = 12
"""Directions of the oriented filter bank (15° apart)."""


def hessian_response(
    image: NDArray[np.float64], sigmas_px: tuple[float, ...]
) -> NDArray[np.float64]:
    """Return the largest scale-normalised ``−σ² λ_min`` over the scales (signed)."""
    best = np.full(image.shape, -np.inf)
    for sigma in sigmas_px:
        hyy = ndimage.gaussian_filter(image, sigma, order=(2, 0))
        hxx = ndimage.gaussian_filter(image, sigma, order=(0, 2))
        hxy = ndimage.gaussian_filter(image, sigma, order=(1, 1))
        mean = (hxx + hyy) / 2.0
        radius = np.sqrt(((hxx - hyy) / 2.0) ** 2 + hxy**2)
        best = np.maximum(best, -(sigma**2) * (mean - radius))
    return best


def oriented_kernel(sigma_px: float, elongation: float, angle: float) -> NDArray[np.float64]:
    """Return a zero-mean line kernel: −∂²G/∂u² across, a long Gaussian along ``angle``.

    The kernel responds positively to a bright line of width ``sigma_px`` running
    along ``angle`` (radians from the x axis), and is scaled so that its absolute
    weights sum to one; the threshold is relative (robust SD), so the scale is free.
    """
    sigma_along = max(sigma_px, elongation * sigma_px)
    half = math.ceil(3.0 * max(sigma_along, sigma_px))
    y, x = np.mgrid[-half : half + 1, -half : half + 1].astype(np.float64)
    along = x * math.cos(angle) + y * math.sin(angle)
    across = -x * math.sin(angle) + y * math.cos(angle)
    gauss_across = np.exp(-0.5 * (across / sigma_px) ** 2)
    second = (1.0 - (across / sigma_px) ** 2) * gauss_across  # −σ² ∂²G/∂u² (shape)
    kernel = second * np.exp(-0.5 * (along / sigma_along) ** 2)
    kernel -= kernel.mean()  # flat background gives no response
    # Scale so that the kernel's absolute weights sum to one: responses of different
    # scales and directions are comparable.
    norm = float(np.abs(kernel).sum())
    return np.asarray(kernel / norm if norm > 0 else kernel, dtype=np.float64)


def oriented_response(
    image: NDArray[np.float64], sigmas_px: tuple[float, ...], elongation: float
) -> NDArray[np.float64]:
    """Return the largest response of the oriented filter bank over directions and scales."""
    best = np.full(image.shape, -np.inf)
    for sigma in sigmas_px:
        for step in range(ORIENTATIONS):
            kernel = oriented_kernel(sigma, elongation, math.pi * step / ORIENTATIONS)
            response = signal.fftconvolve(image, kernel, mode="same")
            best = np.maximum(best, response)
    return np.asarray(best, dtype=np.float64)


def tophat_response(
    image: NDArray[np.float64], sigma_px: float, width_px: float
) -> NDArray[np.float64]:
    """Return the white top-hat of the image, smoothed at ``sigma_px``."""
    from skimage.morphology import disk

    radius = max(1, round(width_px))
    opened = ndimage.grey_opening(image, footprint=disk(radius))  # type: ignore[no-untyped-call]
    return np.asarray(ndimage.gaussian_filter(image - opened, sigma_px), dtype=np.float64)


def line_response(
    image: NDArray[np.float64],
    detector: str,
    sigmas_px: tuple[float, ...],
    *,
    width_px: float,
    elongation: float = 3.0,
) -> NDArray[np.float64]:
    """Return the line response of ``detector`` (see :data:`DETECTORS`).

    ``sigmas_px`` are the filter scales in pixels; ``width_px`` is the expected
    lateral FWHM in pixels, for the top-hat; ``elongation`` sets the length of
    the oriented filters in units of their width.
    """
    if detector not in DETECTORS:
        raise ValueError(f"unknown line detector {detector!r}; choose from {sorted(DETECTORS)}")
    if detector == "hessian":
        return hessian_response(image, sigmas_px)
    if detector == "oriented":
        return oriented_response(image, sigmas_px, elongation)
    if detector == "tophat":
        return tophat_response(image, min(sigmas_px), width_px)
    from skimage import filters

    method: Any = {"frangi": filters.frangi, "sato": filters.sato, "meijering": filters.meijering}[
        detector
    ]
    response = method(image, sigmas=list(sigmas_px), black_ridges=False)
    return np.asarray(response, dtype=np.float64)


__all__ = [
    "DETECTORS",
    "ORIENTATIONS",
    "hessian_response",
    "line_response",
    "oriented_kernel",
    "oriented_response",
    "tophat_response",
]
