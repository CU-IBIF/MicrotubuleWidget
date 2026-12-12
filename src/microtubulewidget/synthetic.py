"""Synthetic microtubule fields with known ground truth (T0.4; SYN-MT, SYN-DEF, SYN-PAIR).

Microtubules are rendered as labelled tubes (:class:`~microtubulewidget.theory.TubeModel`)
seen through a Gaussian PSF and a camera model, so that their widths are
known exactly: the lateral width of a single microtubule is the FWHM of the
lateral Gaussian line-spread function convolved with the projected tube, and
likewise axially (:func:`ground_truth`).

How a field is built:

* **Centrelines** are worm-like chains drawn in a thin layer above the
  coverslip (:func:`worm_like_chain`) or straight lines
  (:func:`straight_filament`); a constant inclination gives tilted filaments.
* **Fluorophores** are placed every few nanometres along each centreline, on
  the tube's shell, with angles and radii from low-discrepancy sequences, so
  any stretch of a few hundred nanometres samples the whole cross-section
  evenly and the rendering is deterministic.
* **Bundles** are 2–3 parallel microtubules a given distance apart, side by
  side in the focal plane (:func:`make_bundle`).
* **Signal** is each fluorophore's Gaussian PSF sampled at the voxel centres
  (:func:`render_signal`), in photons per voxel.
* **Camera**: Poisson shot noise, gain, offset, Gaussian read noise, and
  clipping to the bit depth, so saturation arises naturally from bright
  filaments (:class:`CameraSpec`, as PSFWidget's synthetic beads).

The same filaments rendered with two optics and voxel sizes give a
confocal/super-resolution pair with a known improvement factor.
:func:`optics_from_theory` takes the PSF widths of a real configuration from
PSFWidget's theory.

Coordinates are physical, ``(z, y, x)`` in micrometres, with voxel ``i`` centred at
``i × voxel size``. Widths are FWHM.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

from microtubulewidget.theory.tube import FWHM_PER_SIGMA, TubeModel, convolved_fwhm_nm

Vector3 = tuple[float, float, float]

_GOLDEN_ANGLE = math.pi * (3.0 - math.sqrt(5.0))
_RENDER_HALF_WIDTH_SIGMA = 4.5
_MAX_CHUNK_ELEMENTS = 4_000_000
_DEFAULT_FLUOROPHORE_SPACING_NM = 5.0


@dataclass(frozen=True)
class OpticsSpec:
    """A Gaussian PSF.

    Parameters
    ----------
    fwhm_um
        PSF FWHM ``(z, y, x)`` in micrometres. The lateral widths must be
        equal, so a filament's lateral width does not depend on its direction.
    """

    fwhm_um: Vector3

    def __post_init__(self) -> None:
        if any(f <= 0 for f in self.fwhm_um):
            raise ValueError(f"PSF FWHM must be positive, got {self.fwhm_um}")
        if not math.isclose(self.fwhm_um[1], self.fwhm_um[2], rel_tol=1e-9):
            raise ValueError(f"lateral PSF FWHM must be equal in y and x, got {self.fwhm_um}")

    def sigma_px(self, voxel_size_um: Vector3) -> Vector3:
        """Return the Gaussian standard deviations ``(z, y, x)`` in voxels."""
        sz, sy, sx = (
            f / FWHM_PER_SIGMA / v for f, v in zip(self.fwhm_um, voxel_size_um, strict=True)
        )
        return (sz, sy, sx)


def optics_from_theory(
    modality: str,
    excitation_nm: float | None,
    emission_nm: float,
    numerical_aperture: float,
    refractive_index: float,
    pinhole_au: float | None = None,
) -> OpticsSpec:
    """Return a Gaussian PSF with the widths of PSFWidget's scalar model.

    The FWHM come from :func:`psfwidget.theory.scalar_width` (widefield,
    confocal, spinning disk, or multiphoton; see PSFWidget's THEORY.md), so
    synthetic fields can be made at the resolution of a real configuration.
    The PSF shape stays Gaussian, which keeps the ground truth exact.
    """
    from psfwidget.theory import scalar_width

    width = scalar_width(
        modality, excitation_nm, emission_nm, numerical_aperture, refractive_index, pinhole_au
    )
    return OpticsSpec((width.axial_um, width.lateral_um, width.lateral_um))


@dataclass(frozen=True)
class CameraSpec:
    """Detector model (the same as PSFWidget's synthetic bead fields).

    Parameters
    ----------
    background_photons
        Mean background photons per voxel.
    gain
        Counts per photon.
    offset
        Constant offset in counts.
    read_noise
        Standard deviation of Gaussian read noise in counts.
    bit_depth
        Counts are clipped to ``2**bit_depth - 1``.
    shot_noise
        Whether to apply Poisson noise to the photons.
    """

    background_photons: float = 10.0
    gain: float = 1.0
    offset: float = 100.0
    read_noise: float = 2.0
    bit_depth: int = 12
    shot_noise: bool = True

    def __post_init__(self) -> None:
        if not 1 <= self.bit_depth <= 16:
            raise ValueError(f"bit_depth must be between 1 and 16, got {self.bit_depth}")
        if self.background_photons < 0 or self.gain <= 0 or self.read_noise < 0:
            raise ValueError("background_photons and read_noise must be >= 0 and gain > 0")

    @property
    def max_count(self) -> int:
        """Largest count the detector can report."""
        return int(2**self.bit_depth - 1)


@dataclass(frozen=True)
class Filament:
    """Ground truth for one microtubule, or a bundle of parallel ones.

    Parameters
    ----------
    points_um
        Centreline vertices ``(z, y, x)`` in micrometres, at most a few tens of
        nanometres apart (the rendering interpolates linearly between them).
    photons_per_um
        Signal photons per micrometre of one microtubule.
    members
        Number of parallel microtubules (1 for a single one, 2–3 for a bundle).
    member_spacing_nm
        Centre-to-centre distance between neighbouring members, in the focal
        plane, perpendicular to the centreline.
    label
        Class of the filament for selection tests, e.g. ``"single"``,
        ``"bundle"``, ``"tilted"``, ``"saturated"``.
    """

    points_um: tuple[Vector3, ...]
    photons_per_um: float
    members: int = 1
    member_spacing_nm: float = 0.0
    label: str = "single"

    def __post_init__(self) -> None:
        if len(self.points_um) < 2:
            raise ValueError("a filament needs at least two centreline points")
        if self.photons_per_um < 0:
            raise ValueError("photons_per_um must not be negative")
        if self.members < 1 or self.member_spacing_nm < 0:
            raise ValueError("members must be >= 1 and member_spacing_nm >= 0")

    @property
    def array(self) -> NDArray[np.float64]:
        """Centreline vertices as an ``(n, 3)`` array."""
        return np.asarray(self.points_um, dtype=np.float64)

    @property
    def length_um(self) -> float:
        """Length of the centreline."""
        return float(np.linalg.norm(np.diff(self.array, axis=0), axis=1).sum())

    @property
    def inclination_deg(self) -> float:
        """Largest angle between the centreline and the focal plane."""
        steps = np.diff(self.array, axis=0)
        lateral = np.hypot(steps[:, 1], steps[:, 2])
        return float(np.degrees(np.arctan2(np.abs(steps[:, 0]), lateral)).max())


@dataclass(frozen=True)
class GroundTruth:
    """Widths of a single microtubule in a field (FWHM, nm)."""

    lateral_fwhm_nm: float
    axial_fwhm_nm: float
    psf_fwhm_nm: Vector3
    tube: TubeModel


@dataclass(frozen=True)
class SyntheticField:
    """A rendered field with its ground truth.

    Attributes
    ----------
    data
        Noisy image in counts, ``uint16``, shape ``(nz, ny, nx)``.
    signal_photons
        Noise-free signal photons per voxel, without background.
    expected_counts
        Noise-free expected counts (signal and background) before clipping.
    voxel_size_um
        Voxel size ``(z, y, x)``.
    optics, camera
        The PSF and detector used.
    filaments
        Ground truth for every rendered filament.
    truth
        Widths of a single microtubule.
    """

    data: NDArray[np.uint16]
    signal_photons: NDArray[np.float64]
    expected_counts: NDArray[np.float64]
    voxel_size_um: Vector3
    optics: OpticsSpec
    camera: CameraSpec
    filaments: tuple[Filament, ...]
    truth: GroundTruth
    metadata: dict[str, object] = field(default_factory=dict)

    @property
    def saturated(self) -> NDArray[np.bool_]:
        """Mask of voxels at the detector maximum."""
        return self.data >= self.camera.max_count


def ground_truth(optics: OpticsSpec, tube: TubeModel | None = None) -> GroundTruth:
    """Return the widths of a single microtubule lying in the focal plane.

    The lateral (axial) width is the FWHM of the lateral (axial) Gaussian
    line-spread function convolved with the projected tube. The image profile
    through the centre differs from this by far less than 0.1% for the PSFs
    in scope, because the PSF is much wider than the tube (verified in
    ``tests/test_synthetic.py``).
    """
    tube = tube or TubeModel()
    fz, fy, fx = (1000.0 * f for f in optics.fwhm_um)
    return GroundTruth(
        lateral_fwhm_nm=convolved_fwhm_nm(fy, tube),
        axial_fwhm_nm=convolved_fwhm_nm(fz, tube),
        psf_fwhm_nm=(fz, fy, fx),
        tube=tube,
    )


def peak_photons_per_voxel(
    photons_per_um: float, optics: OpticsSpec, voxel_size_um: Vector3
) -> float:
    """Return the approximate peak signal of one in-focus microtubule, per voxel.

    For a line of ``photons_per_um`` lying along x through voxel centres, the
    peak is ``λ · vx / (2π σy σz)`` with σ in voxels; the tube's finite size
    lowers it by a few per cent. Use it to set a signal-to-noise ratio or to
    make a filament saturate.
    """
    sz, sy, _ = optics.sigma_px(voxel_size_um)
    return photons_per_um * voxel_size_um[2] / (2.0 * math.pi * sy * sz)


# ----------------------------------------------------------------- centrelines


def straight_filament(
    start_um: Vector3,
    end_um: Vector3,
    photons_per_um: float,
    *,
    step_um: float = 0.025,
    label: str = "single",
) -> Filament:
    """Return a straight filament from ``start_um`` to ``end_um``."""
    start = np.asarray(start_um, dtype=np.float64)
    end = np.asarray(end_um, dtype=np.float64)
    length = float(np.linalg.norm(end - start))
    if length <= 0:
        raise ValueError("start and end must differ")
    count = max(2, math.ceil(length / step_um) + 1)
    t = np.linspace(0.0, 1.0, count)[:, None]
    points = start[None, :] + t * (end - start)[None, :]
    return Filament(_as_points(points), photons_per_um, label=label)


def worm_like_chain(
    rng: np.random.Generator,
    start_um: Vector3,
    length_um: float,
    photons_per_um: float,
    *,
    persistence_um: float = 20.0,
    direction_deg: float | None = None,
    inclination_deg: float = 0.0,
    step_um: float = 0.025,
    label: str = "single",
) -> Filament:
    """Return a gently curved filament (a 2D worm-like chain in the focal plane).

    The in-plane direction changes by a Gaussian angle of variance
    ``step / persistence`` at each step; the filament rises at a constant
    ``inclination_deg`` to the focal plane.

    Parameters
    ----------
    rng
        Random generator; the result depends only on its state.
    start_um
        First point ``(z, y, x)``.
    length_um
        Contour length.
    photons_per_um
        Signal photons per micrometre.
    persistence_um
        Apparent persistence length in the image (microtubules in cells look
        far more curved than their mechanical persistence length suggests).
    direction_deg
        Initial in-plane direction from the x-axis towards the y-axis; random
        if omitted.
    inclination_deg
        Constant angle to the focal plane.
    step_um
        Distance between centreline vertices.
    label
        Ground-truth class.
    """
    if length_um <= 0 or persistence_um <= 0 or step_um <= 0:
        raise ValueError("length, persistence, and step must be positive")
    count = max(2, math.ceil(length_um / step_um) + 1)
    step = length_um / (count - 1)
    phi0 = (
        math.radians(direction_deg) if direction_deg is not None else rng.uniform(0, 2 * math.pi)
    )
    turns = rng.normal(0.0, math.sqrt(step / persistence_um), size=count - 1)
    phi = phi0 + np.concatenate([[0.0], np.cumsum(turns[:-1])])
    tilt = math.radians(inclination_deg)
    steps = np.column_stack(
        [
            np.full(count - 1, step * math.sin(tilt)),
            step * math.cos(tilt) * np.sin(phi),
            step * math.cos(tilt) * np.cos(phi),
        ]
    )
    points = np.vstack([np.zeros((1, 3)), np.cumsum(steps, axis=0)]) + np.asarray(start_um)
    return Filament(_as_points(points), photons_per_um, label=label)


def make_bundle(filament: Filament, members: int, spacing_nm: float) -> Filament:
    """Return ``filament`` as a bundle of ``members`` parallel microtubules."""
    if members < 2:
        raise ValueError("a bundle has at least two members")
    return Filament(
        filament.points_um,
        filament.photons_per_um,
        members=members,
        member_spacing_nm=spacing_nm,
        label="bundle",
    )


def shift_filaments(filaments: Sequence[Filament], shift_um: Vector3) -> tuple[Filament, ...]:
    """Return the filaments translated by ``shift_um`` (for registration tests)."""
    offset = np.asarray(shift_um, dtype=np.float64)
    return tuple(
        Filament(
            _as_points(f.array + offset),
            f.photons_per_um,
            members=f.members,
            member_spacing_nm=f.member_spacing_nm,
            label=f.label,
        )
        for f in filaments
    )


def _as_points(points: NDArray[np.float64]) -> tuple[Vector3, ...]:
    return tuple((float(z), float(y), float(x)) for z, y, x in points)


# ------------------------------------------------------------------- rendering


def _van_der_corput(count: int, base: int = 2) -> NDArray[np.float64]:
    """Return terms 1 … ``count`` of the van der Corput sequence in ``base``."""
    values = np.zeros(count, dtype=np.float64)
    index = np.arange(1, count + 1)
    scale = 1.0
    while np.any(index > 0):
        scale /= base
        values += (index % base) * scale
        index //= base
    return values


def fluorophores(
    filament: Filament, tube: TubeModel, spacing_nm: float = _DEFAULT_FLUOROPHORE_SPACING_NM
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Return fluorophore positions ``(n, 3)`` in µm and their photons ``(n,)``.

    Points are spaced ``spacing_nm`` along the centreline; each is moved onto
    the tube's shell at an angle from the golden-angle sequence and a radius
    from the van der Corput sequence (area-uniform), which gives an even,
    deterministic cover of the cross-section.
    """
    if spacing_nm <= 0:
        raise ValueError("spacing_nm must be positive")
    vertices = filament.array
    arc = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(vertices, axis=0), axis=1))])
    spacing_um = spacing_nm / 1000.0
    count = max(1, math.floor(arc[-1] / spacing_um))
    s = (np.arange(count) + 0.5) * (arc[-1] / count)
    centres = np.column_stack([np.interp(s, arc, vertices[:, k]) for k in range(3)])

    segment = np.clip(np.searchsorted(arc, s, side="right") - 1, 0, len(vertices) - 2)
    tangent = vertices[segment + 1] - vertices[segment]
    tangent /= np.linalg.norm(tangent, axis=1, keepdims=True)
    # In-plane normal: perpendicular to the tangent and to z. For a vertical
    # tangent any lateral direction will do.
    up = np.array([1.0, 0.0, 0.0])
    normal = np.cross(tangent, up)
    norms = np.linalg.norm(normal, axis=1, keepdims=True)
    vertical = norms[:, 0] < 1e-9
    normal[vertical] = (0.0, 0.0, 1.0)
    norms[vertical] = 1.0
    normal /= norms
    binormal = np.cross(tangent, normal)

    k = np.arange(count, dtype=np.float64)
    theta = k * _GOLDEN_ANGLE
    r1, r2 = tube.inner_nm / 1000.0, tube.outer_nm / 1000.0
    radius = np.sqrt(r1 * r1 + _van_der_corput(count) * (r2 * r2 - r1 * r1))
    shell = radius[:, None] * (np.cos(theta)[:, None] * normal + np.sin(theta)[:, None] * binormal)

    positions = []
    spacing_members_um = filament.member_spacing_nm / 1000.0
    for member in range(filament.members):
        offset = (member - (filament.members - 1) / 2.0) * spacing_members_um
        positions.append(centres + offset * normal + shell)
    points = np.vstack(positions)
    photons = np.full(points.shape[0], filament.photons_per_um * arc[-1] / count)
    return points, photons


def render_signal(
    shape: tuple[int, int, int],
    voxel_size_um: Vector3,
    filaments: Sequence[Filament],
    optics: OpticsSpec,
    tube: TubeModel | None = None,
    *,
    spacing_nm: float = _DEFAULT_FLUOROPHORE_SPACING_NM,
) -> NDArray[np.float64]:
    """Return the expected signal photons per voxel.

    Each fluorophore contributes its photons times the normalised Gaussian
    PSF sampled at the voxel centres, out to 4.5 σ. Parts of filaments outside
    the image contribute what overlaps it.
    """
    if len(shape) != 3 or any(n < 1 for n in shape):
        raise ValueError(f"shape must be three positive integers, got {shape}")
    if any(v <= 0 for v in voxel_size_um):
        raise ValueError(f"voxel sizes must be positive, got {voxel_size_um}")
    tube = tube or TubeModel()
    sigma = np.asarray(optics.sigma_px(voxel_size_um))
    half = np.ceil(_RENDER_HALF_WIDTH_SIGMA * sigma).astype(int)
    offsets = [np.arange(-h, h + 1) for h in half]
    window = int(np.prod([o.size for o in offsets]))
    chunk = max(1, _MAX_CHUNK_ELEMENTS // window)
    voxel = np.asarray(voxel_size_um, dtype=np.float64)
    norm = 1.0 / (math.sqrt(2.0 * math.pi) * sigma)
    flat = np.zeros(int(np.prod(shape)), dtype=np.float64)

    for filament in filaments:
        points, photons = fluorophores(filament, tube, spacing_nm)
        position_px = points / voxel
        for start in range(0, len(photons), chunk):
            p = position_px[start : start + chunk]
            w = photons[start : start + chunk]
            centre = np.rint(p).astype(int)
            index = [centre[:, a, None] + offsets[a][None, :] for a in range(3)]
            g = [
                norm[a] * np.exp(-0.5 * ((index[a] - p[:, a, None]) / sigma[a]) ** 2)
                for a in range(3)
            ]
            inside = [(index[a] >= 0) & (index[a] < shape[a]) for a in range(3)]
            values = (
                w[:, None, None, None]
                * (g[0] * inside[0])[:, :, None, None]
                * (g[1] * inside[1])[:, None, :, None]
                * (g[2] * inside[2])[:, None, None, :]
            )
            linear = (
                np.clip(index[0], 0, shape[0] - 1)[:, :, None, None] * (shape[1] * shape[2])
                + np.clip(index[1], 0, shape[1] - 1)[:, None, :, None] * shape[2]
                + np.clip(index[2], 0, shape[2] - 1)[:, None, None, :]
            )
            flat += np.bincount(linear.ravel(), values.ravel(), minlength=flat.size)
    return flat.reshape(shape)


def render_field(
    shape: tuple[int, int, int],
    voxel_size_um: Vector3,
    filaments: Sequence[Filament],
    optics: OpticsSpec,
    rng: np.random.Generator,
    *,
    camera: CameraSpec | None = None,
    tube: TubeModel | None = None,
    spacing_nm: float = _DEFAULT_FLUOROPHORE_SPACING_NM,
) -> SyntheticField:
    """Render filaments through the PSF and the camera.

    The output is fully determined by the arguments and the state of ``rng``.
    """
    camera = camera or CameraSpec()
    tube = tube or TubeModel()
    signal = render_signal(shape, voxel_size_um, filaments, optics, tube, spacing_nm=spacing_nm)
    photons = signal + camera.background_photons
    expected = camera.gain * photons + camera.offset
    detected = rng.poisson(photons).astype(np.float64) if camera.shot_noise else photons
    counts = camera.gain * detected + camera.offset
    if camera.read_noise > 0:
        counts = counts + rng.normal(0.0, camera.read_noise, size=shape)
    data = np.clip(np.rint(counts), 0, camera.max_count).astype(np.uint16)
    return SyntheticField(
        data=data,
        signal_photons=signal,
        expected_counts=expected,
        voxel_size_um=voxel_size_um,
        optics=optics,
        camera=camera,
        filaments=tuple(filaments),
        truth=ground_truth(optics, tube),
    )


def make_microtubule_field(
    rng: np.random.Generator,
    *,
    shape: tuple[int, int, int] = (24, 384, 384),
    voxel_size_um: Vector3 = (0.13, 0.05, 0.05),
    optics: OpticsSpec | None = None,
    camera: CameraSpec | None = None,
    tube: TubeModel | None = None,
    n_single: int = 12,
    n_bundles: int = 0,
    n_tilted: int = 0,
    n_saturated: int = 0,
    length_um: tuple[float, float] = (4.0, 10.0),
    peak_snr: float = 30.0,
    layer_um: float | None = None,
    bundle_spacing_nm: tuple[float, float] = (0.0, 40.0),
    tilt_deg: tuple[float, float] = (20.0, 40.0),
) -> SyntheticField:
    """Return a random field of microtubules with injected defects (SYN-MT, SYN-DEF).

    Single microtubules lie in a focal layer at mid-depth (``layer_um`` from
    the first plane). Their brightness gives a cross-section peak of about
    ``peak_snr`` times the Poisson noise of the peak plus background.
    Bundles have 2–3 members ``bundle_spacing_nm`` apart; tilted filaments
    rise at ``tilt_deg`` through the layer; saturated filaments are bright
    enough to clip at the detector maximum. Filaments cross each other at
    random, as in cells. Labels in :attr:`SyntheticField.filaments` give the
    class of each.

    Parameters
    ----------
    rng
        Random generator; the field depends only on its state.
    shape, voxel_size_um
        Image geometry ``(z, y, x)``.
    optics
        Gaussian PSF; default a confocal-like 600 nm axial, 200 nm lateral.
    camera, tube
        Detector and tube models; defaults if omitted.
    n_single, n_bundles, n_tilted, n_saturated
        Number of filaments of each class.
    length_um
        Range of contour lengths.
    peak_snr
        Target peak signal-to-noise ratio of single microtubules.
    layer_um
        Height of the focal layer above the first plane; mid-stack if omitted.
    bundle_spacing_nm, tilt_deg
        Ranges for bundle spacing and inclination.
    """
    optics = optics or OpticsSpec((0.6, 0.2, 0.2))
    camera = camera or CameraSpec()
    extent = np.asarray(shape, dtype=np.float64) * np.asarray(voxel_size_um)
    layer = extent[0] / 2.0 - voxel_size_um[0] / 2.0 if layer_um is None else layer_um

    # Brightness for the target SNR: peak / sqrt(peak + background) = snr.
    b = camera.background_photons
    peak = (peak_snr**2 + math.sqrt(peak_snr**4 + 4.0 * peak_snr**2 * b)) / 2.0
    unit_peak = peak_photons_per_voxel(1.0, optics, voxel_size_um)
    brightness = peak / unit_peak

    def start() -> Vector3:
        y, x = rng.uniform(0.15, 0.85, size=2) * extent[1:]
        return (float(layer), float(y), float(x))

    def lengths() -> float:
        return float(rng.uniform(*length_um))

    filaments: list[Filament] = []
    filaments += [worm_like_chain(rng, start(), lengths(), brightness) for _ in range(n_single)]
    for _ in range(n_bundles):
        single = worm_like_chain(rng, start(), lengths(), brightness)
        members = int(rng.integers(2, 4))
        filaments.append(make_bundle(single, members, float(rng.uniform(*bundle_spacing_nm))))
    for _ in range(n_tilted):
        tilt = float(rng.uniform(*tilt_deg))
        z0, y0, x0 = start()
        length = min(lengths(), 0.8 * extent[0] / math.sin(math.radians(tilt)))
        rise = length * math.sin(math.radians(tilt))
        filaments.append(
            worm_like_chain(
                rng,
                (z0 - rise / 2.0, y0, x0),
                length,
                brightness,
                inclination_deg=tilt,
                label="tilted",
            )
        )
    saturating = 3.0 * (camera.max_count - camera.offset) / camera.gain / unit_peak
    filaments += [
        worm_like_chain(rng, start(), lengths(), saturating, label="saturated")
        for _ in range(n_saturated)
    ]
    result = render_field(shape, voxel_size_um, filaments, optics, rng, camera=camera, tube=tube)
    result.metadata.update({"peak_snr": peak_snr, "layer_um": float(layer)})
    return result


def make_pair(
    rng: np.random.Generator,
    *,
    reference_optics: OpticsSpec,
    enhanced_optics: OpticsSpec,
    reference_voxel_um: Vector3 = (0.13, 0.05, 0.05),
    enhanced_voxel_um: Vector3 = (0.13, 0.035, 0.035),
    shape: tuple[int, int, int] = (24, 320, 320),
    shift_um: Vector3 = (0.0, 0.0, 0.0),
    signal_kept: float = 1.0,
    camera: CameraSpec | None = None,
    **field_options: object,
) -> tuple[SyntheticField, SyntheticField]:
    """Return a reference and an enhanced image of the same filaments (SYN-PAIR).

    The reference is :func:`make_microtubule_field` with ``shape`` and the
    reference voxel size; the enhanced image covers the same extent at its own
    voxel size and optics, with the filaments at ``position - shift_um``, so
    that a point of the enhanced image lies at ``point + shift_um`` in the
    reference (the registration convention). ``signal_kept`` scales the
    enhanced image's brightness, for the bleaching check.
    """
    reference = make_microtubule_field(
        rng,
        shape=shape,
        voxel_size_um=reference_voxel_um,
        optics=reference_optics,
        camera=camera,
        **field_options,  # type: ignore[arg-type]
    )
    extent = np.asarray(shape, dtype=np.float64) * np.asarray(reference_voxel_um)
    enhanced_shape = tuple(round(e / v) for e, v in zip(extent, enhanced_voxel_um, strict=True))
    moved = shift_filaments(reference.filaments, tuple(-s for s in shift_um))  # type: ignore[arg-type]
    dimmed = tuple(
        Filament(
            f.points_um,
            f.photons_per_um * signal_kept,
            members=f.members,
            member_spacing_nm=f.member_spacing_nm,
            label=f.label,
        )
        for f in moved
    )
    enhanced = render_field(
        enhanced_shape,
        enhanced_voxel_um,
        dimmed,
        enhanced_optics,
        rng,
        camera=camera or reference.camera,
        tube=reference.truth.tube,
    )
    enhanced.metadata.update({"shift_um": list(shift_um), "signal_kept": signal_kept})
    return reference, enhanced


__all__ = [
    "CameraSpec",
    "Filament",
    "GroundTruth",
    "OpticsSpec",
    "SyntheticField",
    "fluorophores",
    "ground_truth",
    "make_bundle",
    "make_microtubule_field",
    "make_pair",
    "optics_from_theory",
    "peak_photons_per_voxel",
    "render_field",
    "render_signal",
    "shift_filaments",
    "straight_filament",
    "worm_like_chain",
]
