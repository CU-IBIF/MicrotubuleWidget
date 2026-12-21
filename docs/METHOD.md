# MicrotubuleWidget: Measurement Method

**Status:** Draft v0.1, for review · **Date:** 2026-12-07
**Requirements:** [PLAN.md §3](PLAN.md#3-requirements) · **Verification:** [VV_PLAN.md](VV_PLAN.md)

This document explains what is measured, why it estimates resolution, and
what values to expect. It is the scientific basis for the requirements and
will become the "metric definitions" chapter of the user manual once the
method is implemented and verified.

---

## 1. What a microtubule width measures

A thin straight filament lying in the focal plane is a **line object**. Its
image, across the filament, is the microscope's **line-spread function**
(LSF): the 3D PSF integrated along the filament direction. Measured across
the filament in the plane of best focus, it gives a lateral width; measured
along z through the filament, an axial width.

The LSF is not the PSF profile, but for a Gaussian PSF the two have the same
FWHM, and for real PSFs they differ by a few per cent (the LSF of an Airy
pattern is slightly narrower at half maximum and has weaker side lobes).
MicrotubuleWidget therefore compares the measured width with a **predicted
width computed from the LSF**, never directly with a PSF FWHM (§3).

The filament itself is not infinitely thin. The measured profile is the LSF
convolved with the projected cross-section of the labelled microtubule (§2).
For confocal imaging this adds only a few nanometres; for the super-resolution
modes in scope, about 5%.

## 2. The labelled microtubule

| Quantity | Value | Source |
|---|---|---|
| Microtubule outer diameter | 25 nm | Structural data (13 protofilaments) |
| Diameter decorated by primary + secondary IgG | ≈ 50–60 nm | Weber et al. (1978), immuno-EM |
| Default model | Fluorophores uniform in a cylindrical shell, inner radius 12.5 nm, outer radius 30 nm | Configurable in the profile (`[sample] tube_inner_nm`, `tube_outer_nm`) |
| FWHM of the projected default shell alone | 53 nm | Computed |

The projected profile of a uniform shell (radii r₁ < r₂) at distance x from
the axis is proportional to
`2·(√(r₂² − x²) − √(max(r₁² − x², 0)))` for |x| < r₂.

**Object-size correction (MET-08)** reports, besides the raw width, an
estimate of the LSF width alone, by either

- *quadrature*: `w_LSF ≈ √(w² − w_tube²)` with `w_tube` the FWHM of the
  Gaussian with the shell's variance (≈ 2.355 × √((r₁² + r₂²)/4)); or
- *model fit*: fitting a Gaussian-LSF ⊗ shell model to the aligned average
  profile.

For line-spread widths of 100 nm or more the quadrature estimate is within
0.6% of the exact model (0.05% at 176 nm; 1.3% at 80 nm), checked in
`tests/test_tube.py`.

The raw FWHM is the tracked headline metric; the corrected value is reported
separately with its method (decision D-04).

## 3. Predicted widths (THE-01)

The predicted width is the FWHM of `LSF ⊗ shell`, where the LSF comes from
PSFWidget's theoretical PSF of the channel and modality: the scalar or
vectorial model for widefield, point-scanning, and spinning-disk confocal,
and the image-scanning (pixel-reassignment) model for Airyscan, NSPARC, and
Live-SR (PSFWidget THE-01, THE-08, THE-09).

A microtubule is a line, so its image is the PSF integrated along the
filament: the line spread function (LSF). `theory.predict.predict_width`
renders PSFWidget's 3-D model PSF of the channel (`theory.psf3d.theoretical_psf`,
steps of FWHM/9 laterally and FWHM/16 axially, ±8.5 lateral and ±2.5 axial
FWHMs), sums it along the filament axis, convolves the resulting LSF(z, y)
with the tube's cross-section (12 equal-area rings × 48 sectors), and reads
the FWHMs through the maximum. Integrating along a line makes the LSF
narrower than the PSF laterally and wider axially, so the predicted widths
differ from those of a Gaussian of the PSF FWHM. For the image-scanning modes
PSFWidget gives widths but no 3-D PSF: the ISM widths are scaled by the base
confocal model's LSF/PSF ratios, and a Gaussian of that width is convolved
with the tube.

The table is for the BODIPY FL channel (excitation 488 nm, emission 515 nm),
NA 1.40, oil (n = 1.518), the default tube, and PSFWidget's scalar model. It
ignores processing (deconvolution, Airyscan processing), refractive-index
mismatch, and aberrations, so **real measurements are expected to be
larger**, typically by 10–30% (compare PSFWidget VAL-04's plausible range of
1.0–1.3 for beads). The width predicted from a bead session (THE-03) uses a
Gaussian of the measured bead FWHM convolved with the tube.

| Configuration | PSF lateral | LSF lateral | Predicted MT lateral | PSF axial | LSF axial | Predicted MT axial |
|---|---|---|---|---|---|---|
| Point-scanning confocal, 1 AU | 176 nm | 168 nm | 171 nm | 397 nm | 424 nm | 427 nm |
| Point-scanning confocal, 0.6 AU | 149 nm | 146 nm | 150 nm | 363 nm | 380 nm | 382 nm |
| Image scanning, 1 AU detector (Airyscan- / NSPARC-like, before processing) | 124 nm | 118 nm | 124 nm | 363 nm | 388 nm | 390 nm |
| Spinning disk, 50 µm pinhole at 60× (≈ 1.9 AU; CSU-X1) | 180 nm | 174 nm | 178 nm | 456 nm | 525 nm | 529 nm |
| Spinning disk with photon reassignment (Live-SR-like, before processing) | 121 nm | 117 nm | 123 nm | 376 nm | 433 nm | 434 nm |

The ideal improvement factors from this table are about 1.4 laterally and
1.0–1.2 axially; vendors' processed SR data (with deconvolution) usually
report more (≈ 1.5–1.7 laterally). Measured improvement factors outside
roughly 1.2–2.0 laterally should be investigated (VAL-04).

*Reproduce with* `microtubulewidget.theory.predict.predict_width` on
`psfwidget.theory.channel_theory` of each configuration; `tests/test_predict.py`
checks the confocal row.

## 4. Pipeline

1. **Channels.** The tubulin channel is found by role, emission, or name
   (IMP-03). DAPI (nucleus mask) and phalloidin are optional helpers.
2. **Projection and background.** For segmentation only, the stack is
   smoothed lightly (half the expected PSF σ per axis) and projected to its
   maximum along z, which also gives each pixel's focus plane. A Gaussian
   background (σ 2 µm) is subtracted from the projection. Widths are always
   fitted to the original 3D intensities with a local offset and slope.
   *Why 2D:* the test sample is a flat lamella with filaments at a single
   focus (tilted ones are rejected, SEG-10), and the axial extent of the PSF
   (0.3–0.9 µm) merges filaments a few hundred nm apart in z into one ridge
   in 3D just as in projection; a 2D graph is faster and simpler to verify.
   The 3D information enters through the per-station focus and axial fits.
3. **Ridge filter.** By default a 2D Hessian line filter (largest negative
   eigenvalue, scale-normalised) at 0.75 and 1.0 × the expected lateral σ;
   small scales keep parallel filaments one width apart separate. Other line
   detectors can be chosen (`line_detector`, SEG-15): Frangi vesselness, the
   Sato and Meijering filters (scikit-image), a bank of 12 oriented filters
   (second derivative of a Gaussian across, a Gaussian `line_elongation` × σ
   long along, zero-mean), and a smoothed white top-hat (opening by a disc of
   one expected width). The threshold below is relative to each response's
   own robust spread, so `threshold_k` means the same for all of them. Dim
   filaments are the usual loss; the segmentation test (manual §4.1) previews
   the candidate segments of each detector on the field before analysis.
4. **Mask and skeleton.** Threshold at median + 4 × robust SD of the ridge
   response (user-adjustable or absolute; with `hysteresis_k`, pixels above
   median + `hysteresis_k` × SD that connect to pixels above the threshold
   also join), keeping only pixels that reach a
   quarter of the local ridge maximum within one width (so a bright filament
   does not swallow its dim neighbour); saturated pixels are added to the
   mask so saturated filaments are found and rejected for that reason; small
   objects are removed; 2D skeletonisation.
5. **Graph and segments.** Skeleton pixels with crossing number ≥ 3 are
   junctions. End spurs up to the trim length are pruned; pruned stubs longer
   than the expected width are kept as markers of other filaments' ends.
   Junction zones (radius 2 × expected width) are removed from segments; the
   zone pixels are labelled with the branch they lie on, so the isolation
   test sees a crossing filament but not the segment's own line.
   Centrelines drawn by hand (SEG-16) are added here as segments of their
   own, rasterised along the drawn path; a found segment with more than half
   its pixels within one expected width of a drawn path is dropped, so no
   filament is measured twice. Drawn segments go through the same steps and
   selection, are marked, and the result always carries a warning.
6. **Centrelines.** A smoothing spline through each segment's pixels. Because
   the skeleton steps, its tangent can be off by tens of degrees; the
   stations are therefore measured once, a new spline is fitted through the
   sub-pixel centres of all fitted stations (extended by half a window at
   each end), and the stations are measured again. Curvature is taken as the
   smallest turning radius from chords ±0.25 µm long.
7. **Selection** (SEG-03 … SEG-11), each with a recorded reason, tested in
   this order (the first that applies is recorded):

   | Reason | Test (defaults) |
   |---|---|
   | `saturated` | Any voxel ≥ saturation level in a usable station's measurement volume (raw image if linked) |
   | `short` | Length < 1.0 µm after junction trimming, or too few measurable stations |
   | `curved` | Turning radius < 2 µm |
   | `z_edge` | Focus within ½ axial width of the first or last plane |
   | `tilted` | Inclination to the focal plane > 10°, from the focus of all fitted stations |
   | `poor_fit` | Fewer than half the usable stations pass the fit-quality threshold (R² ≥ 0.8, relative SE ≤ 25%) |
   | `crowded` / `masked` | Usable length < 1.0 µm once crowded stations (below) and stations in the nucleus mask, border or a user exclusion region are dropped; the more common cause is recorded |
   | `low_snr` / `low_sbr` | Cross-section peak SNR < 10 or SBR < 1.5 (background less camera offset) |
   | `bundle` | Integrated cross-section intensity > 1.6 × field median of otherwise accepted segments |
   | `width_outlier` | Segment width beyond 4 × robust SD (at least 2%) of the field median |
   | `manual` | Excluded by a reviewer |

   **Junctions and isolation (SEG-03, SEG-06), per station.** A station is
   *crowded* if, within 3 × expected width of the piece of centreline it
   averages (outside the profile core), there is a pixel of another segment,
   a junction or stub, a pixel of its own skeleton more than one width from
   its own centreline (the same filament looping back), or mask without
   skeleton more than one width from any skeleton (a dim filament that was
   not traced). Stations whose integrated intensity exceeds 1.6 × the segment
   median, or whose width lies beyond 4 × robust SD (at least 2%) of the
   segment median, are treated as crowded too: they sit where another
   filament touches. Crowded and masked stations are still fitted, and used
   for the centreline and tilt, but not for the width. If the remaining
   (usable) stations cover less than the minimum length, the segment is
   rejected for the most common station failure.
8. **Cross-sections.** Every 100 nm along the centreline. Lateral profiles
   use the actual pixel centres in a rectangle ±4 × expected width along the
   normal and ±150 nm along the segment, each plotted at its distance from
   the centreline; only the z direction is interpolated (cubic B-spline) to
   the local focus. Pooling pixel centres avoids the interpolation broadening
   of narrow profiles (up to 1.4% with cubic interpolation in-plane). Axial
   profiles are the mean of those pixels per plane. Order: axial fit (focus),
   lateral fit at that focus, axial fit again at the refined centre.
9. **Fits.** Gaussian + offset + linear slope (lateral) and Gaussian +
   offset (axial), Levenberg–Marquardt with analytic Jacobians; FWHM =
   2√(2 ln 2) σ with standard error; R² and reduced χ². Segment width: the
   median of its usable stations' FWHM (with a median standard error); also
   the FWHM of a single fit to all usable stations' points (aligned
   profile).
10. **Summaries.** Segment: median station FWHM and the FWHM of the aligned
    average profile. Field: length-weighted mean with a bootstrap 95% CI
    (resampling segments, 2000 draws, fixed seed), SD, median, IQR.
11. **Theory and bead link.** Predicted widths (§3) and, when a PSFWidget
    database is configured, bead-predicted widths (THE-03).
12. **Status.** As in PSFWidget: FAIL if a spec limit fails or a Westgard
    rejection rule fires; WARNING for a Westgard warning, a settings change,
    or a processing or bleaching warning; NOT EVALUATED with too few segments
    or no limits yet.

### 4.1 Pairs (CMP)

Both images are analysed as above. The reference (confocal) tubulin channel
is resampled onto the enhanced (SR) image's voxel grid (linear
interpolation, first voxels aligned), which removes the scale difference.
The lateral shift is found by cross-correlation of the maximum projections,
zero-padded so that large shifts do not wrap around; the 3D shift is then
refined on the overlapping parts. Both steps use the upsampled-DFT method
(Guizar-Sicairos et al. 2008) to 1/20 voxel. The shift, the correlation of
the registered images, and the fraction of the enhanced image inside the
reference are reported (CMP-02).

Accepted segments match when their station centres lie within 150 nm of the
other segment's centreline (as a polyline through its stations, in the focal
plane, after the shift) over at least 70% of the shorter segment; each
segment is used once, best coverage first. Widths are compared on the common
part only: the median lateral and axial FWHM of each segment's measured
stations that lie within the tolerance of the other (CMP-03). The
improvement factor is the median matched ratio (reference width / enhanced
width) with a percentile bootstrap CI over matched segments (2000 draws,
fixed seed) and a Wilcoxon signed-rank test of the log widths; the ratio of
the field means and the predicted improvement (ratio of the predicted widths,
§3) are given beside it (CMP-04). On SYN-PAIR (confocal-like 200 nm and
SR-like 130 nm Gaussian PSFs, 0.05 and 0.035 µm pixels, a 3D shift of
0.1, 0.27, −0.33 µm) the registration is within 10 nm and the paired factors
within 2% of the truth (`tests/test_compare.py`).

Unpaired images (different fields) are compared by the ratio of their
length-weighted mean widths, with a CI from independent bootstraps of the two
fields' segments and a Mann-Whitney test (CMP-05).

The bleaching check (CMP-07) compares the signal per µm of filament of the
two images on matched segments: amplitude × lateral FWHM × axial FWHM ×
π/(4 ln 2), over the voxel volume, the counts above background per µm of
filament. It does not depend on resolution or sampling (on SYN-PAIR it
recovers a 30% signal loss to within 3%), but detector gain, detection
efficiency, and processing differ between modalities and enter it too, so a
warning (drop over 20%, second image against first) is a prompt to check
rather than a measurement of bleaching. The SOP's alternating acquisition
order lets the trend separate the two.

### 4.2 Decorrelation resolution (MET-11)

For an orthogonal, segmentation-free figure, the decorrelation analysis of
Descloux et al. (2019) is applied to the in-focus plane (maximum of the
tubulin ridge response) and reported in nm. It responds to SNR and
processing differently from the width, so it is reported beside it, not
combined with it.

## 5. Limits of the method

- Widths are of **immunolabelled** microtubules; a different labelling (e.g.
  directly labelled tubulin or nanobodies) changes the shell model.
- Deconvolution and SR processing are non-linear: the width of processed data
  is a property of optics **and** processing. Comparisons are valid within a
  fixed processing preset.
- The confocal width of a bundle cannot always be distinguished from a single
  microtubule; the intensity test (SEG-09) depends on uniform labelling.
- Axial widths assume microtubules parallel to the coverslip; tilted segments
  are rejected, not corrected.
- Refractive-index mismatch broadens axial widths with depth; the depth
  dependence is reported (MET-10), and the mountant RI must be in the profile
  for the predicted axial width to be meaningful.
