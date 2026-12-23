# MicrotubuleWidget: Project Plan

**Status:** Draft v0.1, for review
**Date:** 2026-12-07
**Current status:** [STATUS.md](STATUS.md)
**Companion documents:** [V&V Plan](VV_PLAN.md) · [Measurement method](METHOD.md) · [User manual (draft)](manual/USER_MANUAL.md) · [Acquisition SOP](manual/ACQUISITION_SOP.md) · [Traceability matrix](traceability.csv)
**Sister project:** [PSFWidget](https://github.com/CU-IBIF/PSFWidget) (bead-based PSF QC)

---

## 1. Purpose and scope

MicrotubuleWidget measures the **effective resolution of a microscope on a
biological specimen**. It works alongside PSFWidget: PSFWidget measures the
point spread function on sub-resolution beads under ideal conditions;
MicrotubuleWidget measures the apparent width of single, immunolabelled
microtubules in fixed cells under the conditions real experiments meet
(mounting medium, labelling, depth, cell background, image processing). It
will:

1. **Segment microtubules** in 3D confocal and super-resolution stacks of a
   standard cell slide, and select only single, isolated, in-focus,
   **unsaturated** microtubules with enough signal to measure.
2. **Measure their width**: lateral and axial FWHM of cross-sections along
   each accepted segment, summarised per segment and per field (mean with
   confidence interval, median, spread).
3. **Compare modalities**: confocal against the super-resolution mode of the
   same instrument (Zeiss LSM 980 / Airyscan, Nikon AX R / NSPARC,
   Yokogawa CSU-X1 / Live-SR), on the same field where possible, as an
   improvement factor; and compare instruments with each other.
4. **Compare with expectations**: with the width predicted from the
   theoretical PSF and a model of the labelled microtubule, and with the
   bead PSF that PSFWidget measured on the same configuration.
5. **Track** every metric over time on Levey-Jennings charts with Westgard
   rules, and **report** (HTML, PDF, CSV, XLSX) with the same database,
   review, approval, and GLP records as PSFWidget.

### 1.1 The sample

The reference sample is a fixed bovine pulmonary artery endothelial (BPAE)
cell slide stained with **DAPI** (nuclei), **Texas Red-X phalloidin**
(F-actin), and an anti-α-tubulin antibody detected with a **BODIPY FL**
secondary antibody (microtubules). This combination matches the commercial
FluoCells prepared slide #2 (Thermo Fisher); the exact product and lot are
open question 1 (§8). Microtubules are measured in the BODIPY FL channel
(488 nm excitation, ~515 nm emission). DAPI and phalloidin are optional
helper channels (§3.2, SEG-11).

Why microtubules: a microtubule is a hollow cylinder 25 nm across; with a
primary and a secondary antibody its labelled diameter is about 50–60 nm,
well below the resolution of every modality in scope. Its image is therefore
close to the **line-spread function** of the microscope, slightly broadened
by a known, small object size (see [METHOD.md](METHOD.md) §2). BPAE cells
are flat and spread, so many microtubules lie near the coverslip, roughly
parallel to it, and are isolated in the cell periphery.

### 1.2 In scope (v1.0)

- Import of 3D (and 3D multichannel) stacks from `.nd2`, `.czi`, `.lif`, and
  `.tif`/`.ome.tif`, through PSFWidget's readers.
- Processed super-resolution data (Airyscan processing, NSPARC, Live-SR, with
  or without deconvolution) with its processing recorded.
- Automated 3D filament segmentation, segment selection with rejection
  reasons, and manual review.
- Lateral and axial width metrics; field summaries; object-size correction.
- Paired (same field) and unpaired comparisons between modalities and
  instruments.
- Predicted widths from PSFWidget's theory; cross-reference to PSFWidget bead
  results.
- An append-only results database with Levey-Jennings charts and Westgard
  rules, reports, exports, scheduled runs, approvals, and audit trail.
- Python API, CLI, and napari GUI in the same style as PSFWidget.

### 1.3 Out of scope (v1.0, candidates for later)

- Other biological structures (actin filaments, nuclear pores, mitochondria)
  as resolution targets. Phalloidin-stained stress fibres are bundles, not
  single filaments, and are not used as a width standard.
- Live cells and time-lapse resolution tracking.
- SIM, STED, SMLM, expansion microscopy, light-sheet. (Their microtubule
  widths could be measured by the same code, but no theory or validation is
  planned.)
- Running deconvolution or Airyscan/NSPARC processing inside the tool; the
  tool analyses what the vendor software produced and records how.
- A shared multi-instrument server or web dashboard (as in PSFWidget,
  cross-instrument views read network reports, not a shared database).

### 1.4 Technology baseline

| Concern | Proposed choice | Rationale |
|---|---|---|
| Language | Python ≥ 3.12 | Same as PSFWidget |
| Shared code | **`psfwidget` as a pinned dependency** (MIT, same organisation): readers, metadata model and resolver, theory, Westgard and baseline engine, report document model and HTML/PDF renderers, path templates, automation (schedules, ledger, lock, backup), GLP helpers (identity, approvals, self-test pattern) | One implementation of the shared parts, identical behaviour, one validation. MicrotubuleWidget pins a released PSFWidget version (D-01, §7) |
| Image processing | `numpy`, `scipy`; `scikit-image` (BSD-3) for Hessian ridge filters and skeletonisation | Standard, BSD; filament graph built in-house (small) to avoid `numba`-based packages; confirmed in the licence audit (T0.5) |
| Storage | SQLite via `sqlite3`, schema and append-only triggers modelled on PSFWidget's | Same GLP properties, same backup and import tools |
| Reports, plots | PSFWidget's report model; `matplotlib`, `reportlab`, `openpyxl` (optional `report` extra) | Same look and outputs |
| GUI | napari plugin (npe2), PySide6 | Same as PSFWidget; installs into the same napari |
| Packaging/CI | `pyproject.toml` (hatchling + hatch-vcs), `pytest`, ruff, mypy, GitHub Actions (Windows, macOS, Linux; Python 3.12–3.14) | Same conventions, same CONTRIBUTING rules |

---

## 2. Stakeholders and user needs

### 2.1 Stakeholders

| Role | Interest |
|---|---|
| **Core facility manager** | Routine resolution QC on a biological sample; evidence of what each super-resolution mode delivers; records for audits, user meetings, and purchasing decisions |
| **Microscope user / researcher** | Which instrument and mode to use for a given structure size; realistic expectations of resolution on cells; numbers to cite in methods sections |
| **Service / application engineer** | Before and after comparison around service; checks that SR modes are aligned and calibrated (e.g. Airyscan detector alignment) |
| **Administrator / IT** | Unattended runs, predictable outputs, backups, low maintenance |
| **QA reviewer** | Attributable, reviewable records (GLP style), as for PSFWidget |

### 2.2 User needs

User needs are what stakeholders want; requirements (§3) say what the system
shall do to meet them. Each requirement traces to at least one need
(`docs/traceability.csv`, column `needs`).

| ID | User need | Source |
|---|---|---|
| UN-01 | Measure effective resolution **on a real biological sample**, not only on beads, so the result reflects labelling, mounting, cell background, and image processing. | Facility manager, users |
| UN-02 | Quantify what each **super-resolution mode** gains over confocal on the same instrument (LSM 980 / Airyscan, AX R / NSPARC, CSU-X1 / Live-SR), ideally on the very same microtubules. | Facility manager, users |
| UN-03 | Compare **instruments and modes with each other** on the same slide to advise users. | Users, facility manager |
| UN-04 | Measure only microtubules that can be trusted: **not saturated**, single (not bundles), isolated, in focus, with enough signal; see why others were rejected. | Facility manager |
| UN-05 | **Track** the result over time and be warned of degradation, like the bead QC. | Facility manager, engineer |
| UN-06 | Use it **like PSFWidget**: same interface, profiles, reports, database, approvals; little new training. | All |
| UN-07 | Know whether the cell result is **consistent with the bead PSF** of the same configuration, to separate instrument faults from sample or processing effects. | Engineer, facility manager |
| UN-08 | Produce **shareable reports** that a non-expert understands (status, figures, provenance). | Facility manager, QA |
| UN-09 | Run **unattended** on an analysis workstation away from the microscopes, without disturbing acquisitions or blocking access to an instrument. | Administrator |
| UN-10 | Have a **standard acquisition procedure** so results are comparable between days, operators, and instruments. | Facility manager |
| UN-11 | Keep **GLP-conformant records** (attributable, auditable, approved), as PSFWidget does. | QA reviewer |

---

## 3. Requirements

Requirement IDs are stable and are referenced by the V&V traceability
matrix. Priority uses MoSCoW: **M** = Must, **S** = Should, **C** = Could.
Where a requirement is met by PSFWidget code, the PSFWidget requirement is
named in brackets; verification of that code is inherited (VV_PLAN §2.5) and
only the integration is re-verified.

### 3.1 Data import (IMP)

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| IMP-01 | The system shall import 3D image stacks from `.nd2`, `.czi`, `.lif`, and `.tif`/`.ome.tif`, using PSFWidget's readers [PSF IMP-01]. | M | UN-01, UN-06 |
| IMP-02 | The system shall support multi-series files (positions, series, or a confocal and an SR image in one file) and let the user select one or several series, with the series dialog of PSFWidget [PSF IMP-02]. | M | UN-02, UN-06 |
| IMP-03 | The system shall identify the **microtubule channel** by the profile's channel role (`role = "tubulin"`), else by emission within a configurable window (default 500–540 nm) or by channel name; it shall let the user choose, and shall optionally identify **nucleus** (DAPI) and **actin** (phalloidin) channels as helper channels. | M | UN-01 |
| IMP-04 | The system shall extract voxel size, objective NA, immersion RI, excitation and emission wavelengths, pinhole, modality, and resolution-enhancement mode from metadata where available [PSF IMP-04]. | M | UN-01, UN-02 |
| IMP-05 | The system shall record the **processing state** of each image: raw, vendor SR processing (e.g. Airyscan processing with its strength and 2D/3D mode; NSPARC; Live-SR), deconvolution (software, algorithm, iterations where recorded), and denoising. Values come from metadata where present, else from the profile or user; unknown processing on an SR image shall give a warning in the results and report. | M | UN-02, UN-03 |
| IMP-06 | The system shall allow any metadata value to be entered or overridden, recording whether it came from the file, the profile, or the user [PSF IMP-05], and shall refuse to analyse a stack lacking voxel size, NA, RI, or emission wavelength, naming what is missing [PSF IMP-06]. | M | UN-06, UN-11 |
| IMP-07 | For processed images whose intensities no longer show detector saturation, the system shall accept a link to the **raw** (unprocessed) acquisition of the same field and use it for the saturation check (SEG-07); without it, the report shall state that saturation was judged on processed data. | S | UN-04 |
| IMP-08 | The system shall record a SHA-256 of every source file (processed and raw) [PSF IMP-09]. | M | UN-11 |
| IMP-09 | The system shall use **microtubule profiles** (TOML) that reference a PSFWidget instrument profile for instrument, objectives, channels, and optics, and add the sample (slide product, lot, mountant RI), channel roles, processing defaults, segmentation and measurement settings, modality pairs, spec limits, and tracking settings. | M | UN-06, UN-10 |
| IMP-10 | The napari plugin shall provide a reader so supported files open by drag and drop and *File → Open* into the analysis widget [PSF IMP-11]. | M | UN-06 |
| IMP-11 | The system shall handle stacks larger than memory by reading one channel at a time and, where needed, analysing in tiles with overlap. | S | UN-09 |
| IMP-12 | The system shall read each channel's **exposure** (or pixel dwell time and accumulation) and **laser power** from the metadata where the file states them for that channel, store them with their origin with every result, and show them in the field and pair reports and the exports. A value the file does not state, or states ambiguously, shall be left blank, not guessed. | M | UN-04, UN-05 |

### 3.2 Segmentation and selection (SEG)

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| SEG-01 | The system shall enhance filaments with a multiscale Hessian ridge filter (scales set from the theoretical PSF of the channel) after background subtraction, and threshold it to a filament mask (automatic threshold, user-adjustable). The filter may work on the focus projection of the stack (METHOD §4, step 2). | M | UN-01 |
| SEG-02 | The system shall skeletonise the mask, build a filament graph, split it into **segments** between junctions and end points, and fit a smooth sub-pixel centreline to each segment, with the local focus z at each station. | M | UN-01 |
| SEG-03 | The system shall reject segment parts within a configurable distance (default 2× expected lateral FWHM) of any **junction or crossing**, and segments that end in such zones shorter than the minimum length. | M | UN-04 |
| SEG-04 | The system shall reject segments shorter than a minimum length (default 1.0 µm after trimming). | M | UN-04 |
| SEG-05 | The system shall reject segments whose curvature radius falls below a minimum (default 2 µm) anywhere along the measured part. | M | UN-04 |
| SEG-06 | The system shall reject segments with another filament within a configurable **isolation distance** of the centreline (default 3× expected lateral FWHM) over the measured part. | M | UN-04 |
| SEG-07 | The system shall reject segments with any voxel at or above the **saturation level** in their measurement volume. The level is the data type maximum, the file's stated bit depth, a configured value, or a clipping plateau inferred from the histogram [as PSF DET-04]; it is taken from the raw image when linked (IMP-07). The fraction of saturated voxels in the tubulin channel shall be reported for the field, with a warning above 0.1%. | M | UN-04 |
| SEG-08 | The system shall reject segments whose cross-sections have a peak signal-to-noise ratio or signal-to-background ratio below configured thresholds (defaults SNR ≥ 10, SBR ≥ 1.5). | M | UN-04 |
| SEG-09 | The system shall reject probable **bundles or doublets**: segments whose integrated cross-section intensity exceeds k × the field median of accepted segments (default k = 1.6), or whose width is an outlier (median ± k·MAD), with the reason recorded. | M | UN-04 |
| SEG-10 | The system shall reject segments inclined to the focal plane by more than a configured angle (default 10°) over the measured part, and segments whose local focus lies within half an axial FWHM of the first or last plane of the stack. | M | UN-04 |
| SEG-11 | The system shall optionally exclude regions: the nucleus (from the DAPI channel, dilated by a margin), the stack border, and user-drawn regions. | S | UN-04 |
| SEG-12 | The system shall let the user **include or exclude** segments manually in the GUI, with reason and reviewer recorded, and recompute summaries [as PSF DET-07]. | S | UN-04, UN-11 |
| SEG-13 | The system shall report the number of candidate, rejected (by reason), and accepted segments and their total accepted length. | M | UN-04, UN-08 |
| SEG-14 | A field with fewer accepted segments than a minimum (default 15) or less accepted length than a minimum (default 20 µm) shall be reported as NOT EVALUATED for width metrics, with the reason. | M | UN-04 |
| SEG-15 | The system shall offer several line detectors for the filament mask (Hessian ridge, Frangi, Sato, Meijering, oriented elongated filters, top-hat), optional hysteresis thresholding, and a segmentation test before analysis that previews the mask and candidate segments of the chosen settings and compares the detectors on the open field, so that dim microtubules are found. | S | UN-01, UN-04 |
| SEG-16 | The system shall let the user add microtubules the segmentation missed by drawing their centrelines; drawn segments are measured and selected like found ones, are marked as drawn by hand, and always give a warning in the result and report. | S | UN-04, UN-11 |
| SEG-17 | The system shall save the analysis settings (segmentation, selection, measurement) to a file and load them again in the GUI and on the command line, so that analyses can be repeated with the same settings. | S | UN-04, UN-06 |

### 3.3 Width metrics (MET)

All metrics are computed per cross-section and per segment, and summarised
per field and channel as n, mean with 95% confidence interval (bootstrap over
segments), SD, median, and IQR. "Width" is FWHM.

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| MET-01 | **Lateral width**: at stations spaced along each accepted segment (default 100 nm), sample the intensity perpendicular to the centreline in its local focal plane, average over a window along the segment (default 300 nm), and fit a 1D Gaussian with constant offset and linear background; report the FWHM. | M | UN-01 |
| MET-02 | **Axial width**: at the same stations, sample along z through the sub-voxel centreline and fit a 1D Gaussian with offset; report the FWHM. | M | UN-01 |
| MET-03 | **Cross-section fit**: optionally fit a 2D Gaussian to the cross-section plane (in-plane normal × z) at each station, giving lateral and axial FWHM together. | S | UN-01 |
| MET-04 | **Segment width**: per segment, the median of its station FWHMs, and the FWHM of the **aligned average profile** (profiles shifted to their fitted centres and averaged), each with its standard error. | M | UN-01 |
| MET-05 | **Field width**: per field and channel, the mean, 95% CI, SD, median, and IQR of segment widths, weighted by segment length (configurable), lateral and axial; a histogram of station and segment widths. | M | UN-01, UN-08 |
| MET-06 | **Fit quality**: R², reduced χ², and FWHM standard error per fit; stations below a fit-quality threshold are excluded from the segment and counted. | M | UN-04 |
| MET-07 | **Signal metrics** per segment: peak, background, SNR, SBR, integrated cross-section intensity (raw and normalised to exposure or dwell time where known). | M | UN-04, UN-05 |
| MET-08 | **Object-size correction**: an estimate of the microtubule-free line-spread width from the measured width and a model of the labelled microtubule (default: fluorophores uniformly in a cylindrical shell of inner radius 12.5 nm and outer radius 30 nm), by quadrature subtraction of the shell's equivalent Gaussian or by fitting the convolved model; the model and method shall be recorded. | S | UN-03, UN-07 |
| MET-09 | **Sampling check**: warn when the lateral pixel size or z step exceeds Nyquist for the expected width of the modality. | M | UN-10 |
| MET-10 | **Field dependence**: segment width against (x, y) position and against depth above the coverslip, with a fitted slope; reported as a figure and two metrics (centre-to-edge width ratio, width change per µm depth). | S | UN-05, UN-07 |
| MET-11 | **Image-based resolution estimate**: Fourier-based decorrelation analysis of the in-focus tubulin plane (Descloux et al., 2019) as an orthogonal, segmentation-free resolution figure, reported alongside the widths. | S | UN-02, UN-03 |
| MET-12 | **Two-filament separation**: for nearly parallel microtubule pairs, the smallest centre distance at which a dip between them is still detected (Sparrow-like criterion), as an empirical two-point resolution. | C | UN-03 |
| MET-13 | **Processing artefact check**: report negative values, clipping at zero, and side-lobe depth (minimum of the aligned average profile relative to background) as indicators of over-processing in deconvolved or SR-processed data. | S | UN-02, UN-03 |

### 3.4 Modality and instrument comparison (CMP)

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| CMP-01 | The system shall form **pairs** of a confocal and an SR acquisition of the same field: from series in one file, from files matched by stage position and time (tolerances configurable), or chosen by the user; pairing rules are defined per modality pair in the profile. | M | UN-02 |
| CMP-02 | The system shall **register** the two images of a pair (translation in 3D with sub-pixel precision, plus scale from the voxel sizes) and report the residual and the overlap. | M | UN-02 |
| CMP-03 | The system shall **match segments** between the two images of a pair (centreline distance after registration below a tolerance, default 150 nm, over ≥ 70% of the shorter segment) and compute per-segment width ratios (confocal / SR) on the common part only. | M | UN-02 |
| CMP-04 | The system shall report the **improvement factor**, lateral and axial: the median of matched per-segment ratios with a 95% bootstrap CI, the number of matched segments, and a paired test of difference; and the ratio of field means. | M | UN-02 |
| CMP-05 | When images are not paired, the system shall compare **field summaries** only, labelled *unpaired*, with a CI from the two independent distributions. | M | UN-02, UN-03 |
| CMP-06 | The system shall produce a **cross-instrument comparison** (all configurations analysed on the same slide in a period): widths, improvement factors, predicted widths, and bead FWHM side by side. | S | UN-03 |
| CMP-07 | The system shall report the change in signal (peak and integrated intensity) between the two images of a pair as a check for photobleaching between acquisitions, with a warning above a configured drop (default 20%). | S | UN-02, UN-10 |

### 3.5 Expected widths and link to PSFWidget (THE)

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| THE-01 | The system shall compute the **predicted microtubule width** (lateral and axial) for each channel and modality: the theoretical PSF from PSFWidget's theory (base modality; image-scanning model for pixel-reassignment modes [PSF THE-01, THE-08, THE-09]) projected along the filament (line-spread function) and convolved with the labelled-microtubule model (MET-08). The model, its inputs, and citations shall be shown in the report. | M | UN-01, UN-03 |
| THE-02 | The system shall report **measured / predicted** ratios for every width metric. For processed SR data (deconvolution, Airyscan processing) the report shall state that the model describes the optical PSF, not the processed result. | M | UN-03 |
| THE-03 | The system shall read a PSFWidget results database **read-only** and find the bead session of the same instrument, objective, channel, and modality closest in time (within a configurable window, default 30 days); it shall report the bead FWHM, the width predicted from it (bead line-spread function ⊗ labelled microtubule), and measured / bead-predicted ratios. | S | UN-07 |
| THE-04 | The system shall support user-defined **specification limits** per configuration (e.g. lateral width ≤ 260 nm confocal, ≤ 170 nm SR; improvement factor ≥ 1.3; measured/predicted ≤ 1.3) and report pass/fail [as PSF THE-06]. No default limits are shipped. | M | UN-05 |
| THE-05 | The system shall show the **aligned average profile** with its fit, the predicted profile, and (when THE-03 applies) the bead-predicted profile on one plot, lateral and axial. | M | UN-07, UN-08 |

### 3.6 Tracking (TRK)

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| TRK-01 | The system shall persist all per-station, per-segment, and per-field results, pair results, analysis settings, software versions (MicrotubuleWidget and PSFWidget), and provenance in a local SQLite database [as PSF TRK-01]. | M | UN-05, UN-11 |
| TRK-02 | Results shall be keyed by **instrument → objective → channel → modality → enhancement mode → processing preset**, with the acquisition date from metadata; pair results are keyed by the pair of configurations. | M | UN-05 |
| TRK-03 | The system shall plot **Levey-Jennings charts** for any tracked metric, establish baselines, evaluate **Westgard rules**, handle events, re-baselining, and exclusions with reasons, and overlay spec limits, using PSFWidget's control and Westgard engine [PSF TRK-03 to TRK-09]. | M | UN-05, UN-06 |
| TRK-04 | The system shall record the **slide** (product, lot, slide ID, date first used) with each session and raise an automatic event when the slide changes, recommending a re-baseline. | M | UN-05, UN-10 |
| TRK-05 | The system shall track the **signal level** (median peak of accepted segments, normalised) as a covariate, so slide fading can be told apart from instrument change, and warn when it falls below a configured fraction of the baseline (default 50%). | S | UN-05 |
| TRK-06 | The system shall support backup (checksum-verified, scheduled, with retention), CSV export, and import (merge) of another database [PSF TRK-10, AUT-07]. | M | UN-09, UN-11 |

**Default tracked metrics:** lateral and axial field width (mean and
median); measured/predicted ratios; improvement factors (pairs); accepted
segment count and length; median SNR; signal level; decorrelation
resolution (if enabled).

### 3.7 Reporting and export (REP)

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| REP-01 | The system shall generate a **session report**: metadata with origins, processing, overview (MIP of the tubulin channel with accepted segments green and rejected red, coded by reason), counts by reason, width summaries and histograms, example cross-sections with fits, aligned average profiles against predicted and bead-predicted profiles, field dependence, sampling and saturation checks, spec and Westgard status, a sample of the segment table, and provenance. | M | UN-08 |
| REP-02 | The system shall generate a **pair report**: both images registered, matched segments, per-segment ratio plot (confocal width against SR width), improvement factors with CIs, bleaching check, and theory. | M | UN-02, UN-08 |
| REP-03 | The system shall generate a **trend report** for a configuration or pair over a date range (Levey-Jennings charts, violations, events, summary) and a **comparison report** (CMP-06). | M | UN-05, UN-03 |
| REP-04 | Reports shall be self-contained **HTML** and **PDF**; results shall export as **CSV** and **XLSX** (stations, segments, fields, pairs), and segment centrelines as CSV for other tools. | M | UN-08 |
| REP-05 | Output shall follow configurable folder and filename templates; existing files are never overwritten [PSF REP-05]. | M | UN-09, UN-11 |
| REP-06 | Each report shall carry provenance (versions, settings, profile hashes, source names and hashes, operator, time) and an overall status: PASS, WARNING, FAIL, or NOT EVALUATED [PSF REP-06, REP-07]. | M | UN-08, UN-11 |
| REP-07 | Reports shall use PSFWidget's report styling and branding (facility name, logo, footer). | S | UN-06 |

### 3.8 Automation (AUT)

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| AUT-01 | The system shall provide a CLI `mtwidget` with `info`, `analyze`, `pair`, `compare`, `track`, `report`, `run`, `watch`, `check-config`, `approve`, `verify`, and `selftest`, mirroring PSFWidget's commands and exit codes. | M | UN-06, UN-09 |
| AUT-02 | The system shall support watch-folder ingestion, scheduled jobs (plain-word and cron schedules), run logs and summaries, per-file error isolation, `STATUS.json` and `ALERT.txt`, reduced process priority, a lock against overlapping runs, and a version-controllable TOML configuration validated on load [PSF AUT-02 to AUT-06, NFR-11]. | M | UN-09 |
| AUT-03 | In watch folders, the system shall form pairs automatically (CMP-01) and analyse a pair when both members have arrived and settled; an unpaired member left longer than a configured time is analysed alone and listed in the run summary. | S | UN-02, UN-09 |

### 3.9 User interfaces (UI)

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| UI-01 | The system shall provide a napari **Microtubule analysis** dock widget: load, series and channel selection, metadata table (overrides in bold orange, missing values in italic red, as PSFWidget UI-06), settings, analyse, review segments in 2D/3D (accepted green, rejected red, by reason), click a segment to see its cross-sections and fits, include/exclude, view metrics, record, report, approve. | M | UN-06 |
| UI-02 | The system shall provide a **Modality comparison** widget: choose or confirm the pair, show both images registered (side by side and overlay), matched segments, and the ratio plot. | M | UN-02 |
| UI-03 | The system shall provide a **Tracking** widget with interactive Levey-Jennings charts, exclusions, and events, as PSFWidget's. | S | UN-05, UN-06 |
| UI-04 | The system shall provide an editor for microtubule profiles. | S | UN-06 |
| UI-05 | Long operations shall run in worker threads with progress, without freezing the UI. | M | UN-06 |
| UI-06 | The system shall offer a synthetic microtubule field under *File → Open Sample*. | S | UN-06 |
| UI-07 | A documented Python API (`microtubulewidget.api`) shall expose the core functions: `read_stack`, `load_microtubule_profile`, `analyze_file`, `analyze_pair`, `analyze_volume`, `review`, `ResultsStore`, and the step-by-step `FieldSession`, `PairSession`, and `TrackingSession` (names revised in M6, D-07). | M | UN-06 |

### 3.10 Non-functional requirements (NFR)

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| NFR-01 | **Accuracy:** on synthetic microtubule fields (labelled tube ⊗ theoretical or Gaussian PSF), sampled at or above Nyquist with cross-section peak SNR ≥ 20, the bias of the segment width shall be ≤ 2% and the field mean width shall be within 3% of the truth (mean over realisations) and within 5% (95th percentile), for true widths from 100 to 400 nm laterally and 300 to 900 nm axially. | M | UN-01 |
| NFR-02 | **Selection:** on synthetic fields with injected crossings, bundles of 2–3 microtubules, saturated segments, and tilted segments, ≥ 95% of defective segments shall be rejected with the correct reason, and ≥ 90% of valid single segments accepted. | M | UN-04 |
| NFR-03 | **Agreement:** on real fields, field mean lateral width shall agree with expert manual line-profile measurement in Fiji (Gaussian fit across the same microtubules) within 5% or within the inter-segment SD, whichever is larger (VAL-01). | M | UN-01 |
| NFR-04 | **Reproducibility:** re-analysis of the same file with the same settings and versions shall give bit-identical results. | M | UN-11 |
| NFR-05 | **Performance:** a 2048 × 2048 × 40, two-channel field shall be analysed in under 2 minutes on a 4-core, 16 GB workstation; a pair in under 4 minutes. | S | UN-09 |
| NFR-06 | **Platforms:** Windows 10/11, macOS (latest two), Linux. | M | UN-06 |
| NFR-07 | **Robustness:** corrupt or unsupported files give a clear error and do not stop batch runs; images with no measurable microtubules give NOT EVALUATED, not a crash. | M | UN-09 |
| NFR-08 | **Data integrity:** the database is append-only; exclusions, inclusions, events, and approvals are audited with user and time [PSF NFR-07]. | M | UN-11 |
| NFR-09 | **Usability:** a PSFWidget user can complete a session analysis in ≤ 10 minutes and a pair analysis in ≤ 15 minutes with the quick start. | S | UN-06 |
| NFR-10 | **Maintainability:** ≥ 85% line coverage of the core package, typed public API, documented modules. | S | UN-06 |
| NFR-11 | **Licensing:** all dependencies compatible with MIT; GPL dependencies flagged before adoption. | M | — |
| NFR-12 | **Deployment:** runs on an analysis workstation away from the microscopes, with a local database that can hold all instruments; acquisition PCs only save images and need no installation; only reports, exports, status files, and backups go to network folders; a database on a network share is refused [PSF NFR-11]. | M | UN-09 |
| NFR-13 | **Compatibility with PSFWidget:** both plugins install in the same environment; MicrotubuleWidget declares a compatible PSFWidget version range, records the version used, and fails its self-test if an incompatible version is installed. | M | UN-06, UN-07 |

### 3.11 Quality assurance for GLP conformance (QA)

As PSFWidget (OECD GLP Principles, Advisory Document No. 17; ALCOA+ records).

| ID | Requirement | Pri | Needs |
|---|---|---|---|
| QA-01 | Every session, pair, event, exclusion, inclusion, report, and approval shall carry the identity of the person (or service account and host) and a UTC time stamp. | M | UN-11 |
| QA-02 | Reports shall be reviewable and approvable by a named person with meaning and comment, stored append-only, tied to the report's SHA-256, with re-issues versioned [PSF QA-02]. | M | UN-11 |
| QA-03 | Every result shall record software versions, settings, and SHA-256 of the microtubule profile, the referenced PSFWidget profile, and the automation configuration. | M | UN-11 |
| QA-04 | Each result shall keep source names, paths, and SHA-256 of all inputs (processed and raw); reports and exports are never overwritten; backups are checksum-verified. | M | UN-11 |
| QA-05 | `mtwidget selftest` shall run known-answer checks on synthetic microtubules (width, selection, pairing, database, reports), record the environment including the PSFWidget version, and write an IQ/OQ record for sign-off. | M | UN-11 |
| QA-06 | The audit trail shall be exportable for a period as CSV and as a review report. | S | UN-11 |
| QA-07 | The validation plan, requirements, traceability matrix, test records, and summary report shall be kept under version control and released with each version. | M | UN-11 |

---

## 4. Architecture overview

```
microtubulewidget/
├── io/            # Thin layer over psfwidget.io: channel roles, processing metadata, raw-file links
├── profiles/      # Microtubule profiles (TOML) referencing PSFWidget instrument profiles
├── synthetic.py   # Synthetic microtubule fields with ground truth (worm-like chains, labelled tube, PSF, noise, defects)
├── segment/       # Background, Hessian ridge filter, mask, skeleton graph, segments, centreline splines, selection filters
├── measure/       # Cross-section sampling, 1D/2D fits, segment and field summaries, object model, decorrelation
├── compare/       # Pairing, 3D registration, segment matching, paired statistics
├── theory/        # Predicted widths: psfwidget.theory PSF → line-spread function ⊗ labelled tube
├── psflink.py     # Read-only access to a PSFWidget results database
├── analysis.py    # The pipeline: analyze_stack → FieldResult; analyze_pair → PairResult
├── review.py      # Manual include/exclude of segments
├── tracking/      # SQLite store (schema of its own; append-only, audited); uses psfwidget.tracking.control/westgard
├── report/        # Session, pair, trend, comparison reports on psfwidget.report's document model and renderers
├── automation/    # CLI `mtwidget`, config, watch folders with pairing; built on psfwidget.automation
└── napari/        # Analysis, comparison, tracking, profile-editor widgets; Qt-free session logic; manifest
```

**Pipeline.** `load → resolve metadata and processing → choose channels →
background → ridge filter → mask → skeleton graph → segments → centrelines →
selection filters → cross-sections → fits → segment and field summaries →
predicted widths and bead link → spec and Westgard → persist → report`. Each
stage has frozen-dataclass inputs and outputs, as in PSFWidget. For a pair:
both images through the pipeline, then `register → match → paired statistics`.

**Database schema (v1).** `sessions` (one image: settings, metadata with
origins, processing, file hashes, slide, host, profile hashes),
`channel_results`, `segments`, `stations` (optional, off by default for
space; segment summaries always kept), `metrics`, `pairs`, `pair_matches`,
`events`, `exclusions`, `approvals`, `audit_log`, `schema_version`. Every
table except `schema_version` is append-only by trigger.

**Use of PSFWidget.** Only PSFWidget's public API is used: the modules listed
in its `tools/build_api_docs.py` (its API reference), names without a leading
underscore. The names used are listed in [PSFWIDGET_API.md](PSFWIDGET_API.md). Anything MicrotubuleWidget needs that is private in PSFWidget is
proposed upstream as public API rather than imported privately (D-01).

---

## 5. Work breakdown (tasks)

Task IDs map to requirements in brackets.

### WP0: Foundation
- T0.1 Repository scaffolding mirroring PSFWidget (src layout, hatch-vcs versions, ruff, mypy strict, pre-commit, CI matrix, requirement markers and `tools/traceability.py`) [NFR-06, NFR-10, QA-07].
- T0.2 Dependency on a pinned PSFWidget release; inventory of the PSFWidget public API used; upstream issues for anything missing [NFR-13].
- T0.3 **Reference data**: paired confocal/SR stacks of the BPAE slide from each instrument per the [acquisition SOP](manual/ACQUISITION_SOP.md): LSM 980 confocal + Airyscan (CZI, raw and processed), AX R confocal + NSPARC (ND2), CSU-X1 + Live-SR (ND2 or TIFF, raw and processed). Three fields per pair, plus one deliberately saturated field and one undersampled field. Manifest with SHA-256; files kept out of git.
- T0.4 **Synthetic generator** [NFR-01, NFR-02]: worm-like-chain filaments in a thin layer above the coverslip, rendered as a labelled tube, convolved with a Gaussian or PSFWidget theoretical PSF, with background haze, Poisson and read noise, crossings, bundles, tilts, saturation, and a nucleus; seeded; ground-truth widths and segment labels.
- T0.5 Licence audit (scikit-image and any new dependency) [NFR-11].

### WP1: Import and profiles
- T1.1 Channel roles and tubulin-channel identification [IMP-03].
- T1.2 Processing metadata: Airyscan processing parameters from CZI; NSPARC and Live-SR flags and deconvolution records from ND2; profile defaults and overrides [IMP-05].
- T1.3 Raw-file links [IMP-07]; hashes [IMP-08].
- T1.4 Microtubule profile schema, loader, and validation, referencing PSFWidget profiles [IMP-09].
- T1.5 napari reader [IMP-10]; tiled analysis [IMP-11].

### WP2: Segmentation and selection
- T2.1 Background subtraction and multiscale Hessian ridge filter on the focus projection; threshold [SEG-01].
- T2.2 Skeleton, graph, segments, sub-voxel centreline splines with local focus [SEG-02].
- T2.3 Selection filters with reasons: junctions, length, curvature, isolation, saturation, SNR/SBR, bundles, tilt, z-edges, masks [SEG-03 … SEG-11, SEG-13, SEG-14].
- T2.4 Manual review [SEG-12].

### WP3: Width metrics
- T3.1 Cross-section sampling (spline interpolation; stations; window averaging) [MET-01, MET-02].
- T3.2 1D fits with analytic Jacobians and standard errors; 2D cross-section fit [MET-01 … MET-03, MET-06].
- T3.3 Segment and field summaries; aligned average profiles; bootstrap CIs [MET-04, MET-05].
- T3.4 Signal metrics, normalisation [MET-07]; Nyquist check [MET-09].
- T3.5 Labelled-tube model and object-size correction [MET-08].
- T3.6 Field dependence [MET-10]; processing artefact indicators [MET-13].
- T3.7 Decorrelation analysis [MET-11]; two-filament separation [MET-12].
- T3.8 Accuracy study on synthetic data, published as `docs/validation/width_accuracy.md` [NFR-01, NFR-02].

### WP4: Theory and PSFWidget link
- T4.1 Predicted widths from `psfwidget.theory` (line-spread function of the scalar, vectorial, and ISM models ⊗ tube) [THE-01, THE-02].
- T4.2 Read-only PSFWidget database link and bead-predicted widths [THE-03].
- T4.3 Spec limits [THE-04]; profile comparison figure [THE-05].

### WP5: Comparison
- T5.1 Pairing rules [CMP-01]; 3D registration (phase correlation with sub-pixel refinement and scale) [CMP-02].
- T5.2 Segment matching and paired statistics [CMP-03, CMP-04]; unpaired comparison [CMP-05]; bleaching check [CMP-07].
- T5.3 Cross-instrument comparison [CMP-06].

### WP6: Tracking, reports, automation, GLP
- T6.1 Schema, store, triggers, audit, migrations [TRK-01, TRK-02, NFR-08, QA-01].
- T6.2 Control charts and Westgard via PSFWidget; slide events; signal covariate [TRK-03 … TRK-05].
- T6.3 Backup, export, import [TRK-06].
- T6.4 Session, pair, trend, comparison reports; exports; templates; status [REP-01 … REP-07].
- T6.5 CLI and automation with pairing in watch folders [AUT-01 … AUT-03].
- T6.6 Approvals, verify, self-test, audit review [QA-02 … QA-06].

### WP7: napari GUI
- T7.1 Analysis widget [UI-01, UI-05, SEG-12].
- T7.2 Comparison widget [UI-02].
- T7.3 Tracking widget and profile editor [UI-03, UI-04]; sample data [UI-06].

### WP8: Documentation and release
- T8.1 User manual, acquisition SOP, metric definitions, method document [UN-10].
- T8.2 API reference (pdoc) [UI-07].
- T8.3 Packaging and release workflow; validated pins including the PSFWidget version [NFR-13].

### WP9: Validation execution (VV_PLAN §2.4)
- T9.1 Protocols VAL-01 to VAL-09 written and approved before execution.
- T9.2 Studies with facility staff and instruments; records; V&V summary report [QA-07].

---

## 6. Milestones

Durations are indicative for about one developer with facility staff for
data and validation. Much of the tracking, reporting, automation, and GLP
work reuses PSFWidget, which shortens M4.

| Milestone | Content | Exit criteria | Est. end |
|---|---|---|---|
| **M0: Foundation** | WP0, this plan approved | CI green on 3 OSes; synthetic generator with ground truth; ≥ 1 paired reference set per instrument; requirements baselined | Week 2 |
| **M1: Import and profiles** | WP1 | All formats and processing states load with correct metadata and origins on the reference set; profiles validate | Week 4 |
| **M2: Segmentation and widths (MVP)** | WP2, WP3 Musts | NFR-01 and NFR-02 met on synthetic data; CLI `analyze` writes CSV; first look at real data with the facility | Week 9 |
| **M3: Theory and comparison** | WP4, WP5 | Predicted widths verified; pairs registered and matched on all three instrument pairs; improvement factors reported | Week 12 |
| **M4: Tracking, reports, automation (alpha)** | WP6 | Session, pair, trend reports in HTML and PDF; unattended watch-folder run with pairing for 1 week on a test machine | Week 15 |
| **M5: GUI and Shoulds (beta)** | WP7; remaining Shoulds | GUI test script passes; usability session; beta on the three instrument pairs | Week 19 |
| **M6: Validation and v1.0** | WP8, WP9 | All Musts verified; VAL-01 to VAL-09 passed; ≥ 4 weeks of parallel run; summary report signed | Week 23 |

**Progress (2026-12-08):** M0 is under way: T0.1, T0.2, T0.4, and T0.5 are
done; T0.3 (reference images) and plan approval are open. See
[STATUS.md](STATUS.md).

**Critical path:** reference data (T0.3) and synthetic generator (T0.4) →
segmentation and widths (WP2–WP3) → comparison (WP5) → validation. Baseline
sessions should start at M2 with the CLI, so Levey-Jennings limits exist by
M6.

---

## 7. Decisions

| ID | Decision | Rationale | Status |
|---|---|---|---|
| D-01 | **Separate package depending on PSFWidget** (not a fork, not a module inside PSFWidget). | Keeps PSFWidget's validated scope unchanged; shared code has one implementation; both install side by side. If shared code grows, it can later move to a common package. | Proposed |
| D-02 | **Own results database**, with PSFWidget's schema conventions, linked read-only to PSFWidget's. | Different result shapes (segments vs beads); keeps each tool's GLP record self-contained; cross-reference by configuration keys and dates. | Proposed |
| D-03 | **Microtubule profiles reference PSFWidget instrument profiles** rather than extending them. | PSFWidget rejects unknown keys by design; one source of truth for optics and channel matching. | Proposed |
| D-04 | **FWHM from Gaussian fits** to cross-sections, plus the model-based correction as a separate metric. | Matches how microtubule widths are reported in the literature and by vendors; the raw FWHM stays comparable to manual measurements (NFR-03). | Proposed |
| D-05 | **Mean with bootstrap CI as the headline width**, median and distribution also shown. | The request is for the average width; the CI shows whether a difference between modalities is real. Median is tracked too, being robust to residual bundles. | Proposed |
| D-06 | **Paired, same-field comparison is the primary SR comparison**; unpaired is a labelled fallback. | Removes cell-to-cell and labelling variation from the improvement factor. | Proposed |
| D-07 | **The Python API is the GUI's sessions plus two one-call functions** (`analyze_file`, `analyze_pair`), all running the command line's code. UI-07's draft names were changed to match: `analyze_file` (it opens files; `analyze_volume` takes arrays), `ResultsStore` (PSFWidget's `ResultsDatabase` is a different class), `FieldSession` (PSFWidget's `AnalysisSession` is bead-specific). | One implementation for CLI, GUI, and scripts, so results agree whichever way they were made; no name clashes with PSFWidget's API. | Proposed (M6) |

---

## 8. Open questions for stakeholders

1. **Slide:** Is the sample Thermo Fisher FluoCells prepared slide #2 (BPAE;
   anti-α-tubulin + BODIPY FL secondary; Texas Red-X phalloidin; DAPI)? Its
   lot number and mountant (refractive index) are needed for the profiles.
   Will one slide be used for all instruments, and how many spare slides of
   the same lot are available?
2. **Objectives:** Which objective per instrument (e.g. 63×/1.40 oil on the
   LSM 980, 60×/1.42 or 100×/1.45 oil on the AX R, 60×/1.40 or 100×/1.45 oil
   on the CSU-X1)? The same NA on all instruments makes comparison simpler.
3. **SR processing:** Which processing is standard per mode: Airyscan
   processing strength (auto or fixed) and 2D/3D; NSPARC with or without
   NIS deconvolution (and which algorithm); Live-SR processing settings? Will
   raw data be kept for the saturation check (IMP-07)?
4. **Live-SR data path:** Is the CSU-X1 / Live-SR system run from NIS-Elements
   (ND2) or MetaMorph (TIFF/STK)? A MetaMorph TIFF would need a profile with
   all optics, as it records little metadata.
5. **Confocal settings:** Pinhole for the confocal arm of each pair (1 AU?),
   and detector (on the LSM 980, GaAsP vs the Airyscan detector in confocal
   mode).
6. **Helper channels:** Should phalloidin be measured at all (e.g. a check
   of 561/594 nm resolution), or only used for masks? Should DAPI-based
   nuclear exclusion be on by default?
7. **Spec limits and cadence:** Facility-defined limits, as for PSFWidget?
   How often (monthly per instrument pair?), and is a session three fields?
8. **Comparison with beads:** Is the PSFWidget database on the same PC as the
   cell analysis (THE-03 reads it locally), or should the link read exported
   CSVs from the network folder?
9. **Manual reference method** for VAL-01: who performs the Fiji line-profile
   measurements, and how many microtubules per field?

---

## 9. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Bundles of 2–3 microtubules look like single ones at confocal resolution | Width biased upward, mostly in confocal, so improvement factors are wrong | Intensity-quantisation filter (SEG-09) calibrated on SR images where bundles separate; paired matching makes SR the arbiter; report integrated-intensity histogram |
| SR processing (deconvolution, Airyscan strength) changes widths non-linearly | Widths reflect processing, not optics; drift when presets change | Processing recorded and part of the tracking key (IMP-05, TRK-02); fixed presets in the SOP; artefact indicators (MET-13) |
| Saturation hidden by processing | Saturated microtubules accepted | Raw-file link (IMP-07); SOP requires checking raw histograms; field saturation fraction reported |
| Slide fades or ages; labelling varies between slides | Signal drift misread as instrument drift; step changes at slide change | Signal covariate (TRK-05); slide identity and automatic event (TRK-04); same lot for spares |
| Photobleaching between confocal and SR acquisitions | SNR differs within a pair | Bleaching check (CMP-07); SOP alternates acquisition order |
| Microtubules not flat in z | Lateral width broadened; axial width biased | Tilt filter (SEG-10); local focus per station |
| Undersampled confocal or SR images | Width overestimated | Nyquist check (MET-09); SOP pixel sizes |
| RI mismatch (mountant vs oil) and depth | Axial width larger than theory | Mountant RI in the profile; PSFWidget's mismatch model (vectorial) in THE-01; depth recorded |
| Breaking changes in PSFWidget | MicrotubuleWidget breaks or changes results | Pinned compatible range (NFR-13); CI against the pinned and latest PSFWidget; public API only |
| Labelled-tube model uncertain (antibody size, labelling density) | Object correction off by a few nm | Correction reported separately (MET-08); raw FWHM is the tracked metric; parameters configurable and cited |
| Few isolated microtubules in some cells | NOT EVALUATED fields | SOP field selection (flat peripheral regions); minimum counts (SEG-14); several fields per session |

---

## 10. References

- Weber, K., Rathke, P. C., & Osborn, M. (1978). Cytoplasmic microtubular images in glutaraldehyde-fixed tissue culture cells by electron microscopy and by immunofluorescence microscopy. *PNAS*, 75(4), 1820–1824. (Antibody-decorated microtubule diameter ≈ 60 nm)
- Sato, Y., et al. (1998). Three-dimensional multi-scale line filter for segmentation and visualization of curvilinear structures in medical images. *Med. Image Anal.*, 2(2), 143–168.
- Frangi, A. F., et al. (1998). Multiscale vessel enhancement filtering. *MICCAI*, 130–137.
- Descloux, A., Grußmayer, K. S., & Radenovic, A. (2019). Parameter-free image resolution estimation based on decorrelation analysis. *Nat. Methods*, 16, 918–924.
- Huff, J. (2015). The Airyscan detector from ZEISS: confocal imaging with improved signal-to-noise ratio and super-resolution. *Nat. Methods*, 12, i–ii.
- Sheppard, C. J. R. (1988). Super-resolution in confocal imaging. *Optik*, 80(2), 53–54.
- Müller, C. B., & Enderlein, J. (2010). Image scanning microscopy. *Phys. Rev. Lett.*, 104, 198101.
- Azuma, T., & Kei, T. (2015). Super-resolution spinning-disk confocal microscopy using optical photon reassignment. *Opt. Express*, 23(11), 15003–15011. (Optical photon reassignment in spinning-disk confocal)
- Cole, R. W., Jinadasa, T., & Brown, C. M. (2011). Measuring and interpreting point spread functions to determine confocal microscope resolution and ensure quality control. *Nat. Protoc.*, 6, 1929–1941.
- Guizar-Sicairos, M., Thurman, S. T., & Fienup, J. R. (2008). Efficient subpixel image registration algorithms. *Opt. Lett.*, 33(2), 156–158.
- Wilcoxon, F. (1945). Individual comparisons by ranking methods. *Biometrics Bulletin*, 1(6), 80–83.
- Westgard, J. O., et al. (1981). A multi-rule Shewhart chart for quality control in clinical chemistry. *Clin. Chem.*, 27(3), 493–501.
- OECD (1998). Principles on Good Laboratory Practice; OECD (2016). Advisory Document No. 17, Application of GLP Principles to Computerised Systems.
- PSFWidget: [PLAN.md](https://github.com/CU-IBIF/PSFWidget/blob/main/docs/PLAN.md), [THEORY.md](https://github.com/CU-IBIF/PSFWidget/blob/main/docs/THEORY.md).
