# MicrotubuleWidget User Manual

**Status:** Draft v0.1 · **Date:** 2026-12-07

> **This manual describes the planned v1.0.** It is written ahead of the
> implementation, from the requirements in [PLAN.md](../PLAN.md), so that
> users and the facility can review the workflow before it is built. Commands,
> defaults, and screens may change; each will be checked against the
> software before release (WP8). Requirement IDs are given in brackets.

## Contents

1. [Introduction](#1-introduction)
2. [Installation](#2-installation)
3. [Preparing and acquiring images](#3-preparing-and-acquiring-images)
4. [The napari GUI](#4-the-napari-gui)
5. [Microtubule profiles](#5-microtubule-profiles)
6. [The command line](#6-the-command-line)
7. [Understanding the results](#7-understanding-the-results)
8. [Comparing modalities and instruments](#8-comparing-modalities-and-instruments)
9. [Tracking over time](#9-tracking-over-time)
10. [Reports and exports](#10-reports-and-exports)
11. [Unattended runs](#11-unattended-runs)
12. [Records, review, and approval (GLP)](#12-records-review-and-approval-glp)
13. [Python API](#13-python-api)
14. [Troubleshooting](#14-troubleshooting)
15. [Reference](#15-reference)

---

## 1. Introduction

MicrotubuleWidget measures how sharply a microscope images **microtubules
in fixed BPAE cells**, as a check of resolution on a real biological sample.
It is the companion of **PSFWidget**, which measures the PSF on beads. Both
run in napari, share instrument profiles, look alike, and keep the same kind
of results database and records.

Use it to:

- check the resolution of a confocal or super-resolution configuration on
  cells, session after session;
- see what Airyscan, NSPARC, or Live-SR gains over confocal on the **same
  microtubules**;
- compare instruments on the same slide;
- see whether the cell result agrees with the bead PSF.

### 1.1 The workflow

```
acquire (SOP) → open in napari or drop in a watch folder → choose tubulin channel
 → segment → select single, unsaturated, isolated microtubules → measure widths
 → compare with theory, with beads, and with the paired image
 → record in the database → report → review and approve → track over time
```

### 1.2 Words used in this manual

| Word | Meaning |
|---|---|
| **Field** | One 3D image (one series of a file). |
| **Session** | One analysed field, recorded in the database. |
| **Pair** | A confocal and an SR image of the same field. |
| **Segment** | A piece of a microtubule between crossings or ends. |
| **Station** | A point along a segment where a cross-section is measured (every 100 nm). |
| **Width** | Full width at half maximum (FWHM) of a Gaussian fitted to a cross-section, in nm. Lateral = in the focal plane, across the microtubule; axial = along z. |
| **Improvement factor** | Confocal width ÷ SR width, from matched segments of a pair. |
| **Predicted width** | The width expected from the theoretical PSF and the labelled-microtubule model. |
| **Bead-predicted width** | The width expected from the bead PSF that PSFWidget measured on the same configuration. |
| **Configuration** | Instrument → objective → channel → modality → SR mode → processing preset. Results are tracked per configuration. |
| **Profile** | A TOML file describing the sample, channels, processing, settings, and limits, referring to a PSFWidget instrument profile. |

## 2. Installation

MicrotubuleWidget needs Python 3.12 or newer and installs PSFWidget with it.

```bash
python -m pip install "microtubulewidget[napari,reports] @ git+https://github.com/CU-IBIF/MicrotubuleWidget.git"
mtwidget selftest
```

The `reports` extra (matplotlib, reportlab, openpyxl) is needed for report
figures, PDF, and XLSX; `charts` alone (matplotlib) for control charts.

If PSFWidget is already installed, the same environment is used; the
self-test fails with a clear message if the installed PSFWidget version is
not compatible [NFR-13]. PSFWidget's [install guide](https://github.com/CU-IBIF/PSFWidget/blob/main/docs/manual/INSTALL.md)
applies otherwise unchanged (Windows, macOS, Linux; scheduled tasks).

## 3. Preparing and acquiring images

Follow the [acquisition SOP](ACQUISITION_SOP.md). In short:

- BPAE slide; measure the **BODIPY FL tubulin** channel (488 nm).
- **No saturation** in the tubulin channel; keep the raw SR data.
- Nyquist sampling: confocal ≤ 60 nm pixels, SR ≤ 40 nm; z step ≤ 150 / 120 nm.
- Flat peripheral cell regions with single, separated microtubules.
- Image each field in confocal **and** SR mode without moving the stage.
- Fixed settings and processing per configuration.

## 4. The napari GUI

Start `napari` and open *Plugins → MicrotubuleWidget*. There are four
widgets: **Microtubule analysis**, **Modality comparison**, **Microtubule
tracking**, and **Microtubule profile editor**. *File → Open Sample →
MicrotubuleWidget* opens a synthetic field with known widths for practice
[UI-06].

### 4.1 Microtubule analysis [UI-01]

**Load.** Drag a file onto napari or use *Browse*. A file with several
series shows the series dialog (as in PSFWidget) [IMP-02]. Choose a
**profile**; without one, every required value must come from the file or be
typed in.

**Channels.** The tubulin channel is chosen from the profile's role, else
from the emission wavelength (500–540 nm) or the name [IMP-03]. Check it in
the *Channels* box; optionally pick the DAPI channel for the nucleus mask.

**Metadata and processing.** The table lists voxel size, NA, refractive
indices, wavelengths, pinhole, modality, SR mode, and **processing** (e.g.
"Airyscan 3D, strength 4.5" or "NSPARC + Richardson-Lucy 20 it."). Values you
change are shown in **bold orange**; missing required values in *italic
red*. The *Origin* column says whether a value came from the file, the
profile, or you [IMP-05, IMP-06]. For processed SR data, set *Raw file* to
the unprocessed acquisition so saturation is judged on it [IMP-07].

**Settings.** The defaults come from the profile. The most used:

| Setting | Default | Effect |
|---|---|---|
| Threshold | auto | Ridge response threshold for segmentation; lower finds more, fainter filaments |
| Min. length | 1.0 µm | Shortest segment measured |
| Isolation | 3 × expected width | Minimum distance to the next filament |
| Max. tilt | 10° | Steeper segments are rejected |
| Bundle factor | 1.6 | Segments brighter than this × the median are treated as bundles |
| Exclude nucleus | on (if DAPI chosen) | Ignores filaments over the nucleus |

**Analyse.** Click *Analyse*. Progress is shown; napari stays responsive
[UI-05]. Layers appear:

- `segments: accepted` (green) and `segments: rejected` (red; hover to see the
  reason), in 2D and 3D;
- `junctions` (small yellow points);
- `masks` (nucleus, user regions; hidden by default).

**Review.** Click a segment to see, in the *Segment* panel: its stations, an
example lateral and axial cross-section with the fit, the aligned average
profile, its width ± SE, SNR, and integrated intensity. Select segments and
press *Exclude…* or *Include…* (reason and your name required); summaries and
status are recomputed [SEG-12]. Draw a shape on the `user regions` layer to
exclude an area [SEG-11].

**Results.** The *Results* tab shows counts by rejection reason, lateral and
axial field widths (mean, 95% CI, median, IQR), the width histograms,
measured/predicted and measured/bead-predicted ratios, spec checks, and the
status.

**Record, report, approve.** *Record* writes the session to the database;
*Report* writes HTML/PDF/CSV/XLSX to the configured folder; *Approve…*
signs the report (section 12).

### 4.2 Modality comparison [UI-02]

1. Load the confocal image and the SR image (or a file containing both as
   series). If the folder holds candidate partners, the widget proposes the
   pair by stage position and time [CMP-01]; confirm or change it.
2. *Analyse pair*: both images are analysed (or existing analyses reused),
   registered, and segments matched [CMP-02, CMP-03].
3. View: side by side with linked cameras, or as an overlay (confocal
   magenta, SR green); matched segments share a colour; the registration
   shift and residual are shown.
4. The *Ratios* plot shows each matched segment's confocal width against its
   SR width, with the line of equal width and the median improvement factor.
   Click a point to highlight the segment in both images.
5. *Results*: improvement factor lateral and axial with 95% CI, number of
   matched segments, paired test, bleaching check, predicted improvement.
6. *Record* and *Report* write the pair results and the pair report.

### 4.3 Microtubule tracking [UI-03]

As PSFWidget's tracking widget: configurations (and pairs) with their latest
status; a Levey-Jennings chart per metric with hover details; exclusions and
re-inclusions with a reason; events (service, slide change, processing
change) with optional new limits; chart export.

### 4.4 Microtubule profile editor [UI-04]

Forms for the sample, channel roles, processing presets, settings, modality
pairs, spec limits, and tracking; the referenced PSFWidget profile is shown
read-only (edit it with PSFWidget's editor). Only a valid profile can be
saved.

## 5. Microtubule profiles

A microtubule profile refers to a PSFWidget instrument profile, which
supplies the instrument, objectives, channels, and optics; the microtubule
profile adds what is specific to cells [IMP-09]. Paths are relative to the
profile file. Example (LSM 980 with Airyscan; see
[`examples/profiles/`](../../examples/profiles/)):

```toml
[profile]
id = "lsm980-mt"
psf_profile = "../../PSFWidget/examples/profiles/lsm980.toml"   # PSFWidget instrument profile

[sample]
product = "FluoCells prepared slide #2"   # BPAE: DAPI, Texas Red-X phalloidin, anti-tubulin + BODIPY FL
lot = "TBD"
slide_id = "BPAE-01"
mountant_ri = 1.46                        # sample RI for the predicted width, unless set with --set
tube_inner_nm = 12.5                      # labelled-microtubule model (METHOD.md §2)
tube_outer_nm = 30.0

[roles]                                              # PSFWidget channel ids
tubulin = { channel = "green", emission_nm = 515 }   # BODIPY FL (488 nm)
nucleus = { channel = "blue" }                       # DAPI, optional
actin = { channel = "orange", emission_nm = 615 }    # Texas Red-X phalloidin, optional, not measured

[[processing]]
id = "airyscan-3d-auto"
match = { enhancement = "Airyscan" }
description = "Airyscan processing, 3D, auto strength"
raw_required = true      # saturation judged on the unprocessed CZI

[[processing]]
id = "confocal-raw"
match = { enhancement = "none" }

[[pair]]
id = "confocal-vs-airyscan"
reference = { modality = "confocal", processing = "confocal-raw", pinhole_airy = 1.0 }
enhanced  = { enhancement = "Airyscan", processing = "airyscan-3d-auto" }
max_stage_distance_um = 5
max_time_min = 15

[analysis]
min_length_um = 1.0
isolation_factor = 3.0
max_tilt_deg = 10
bundle_factor = 1.6
exclude_nucleus = true   # reject segments over nuclei (DAPI role) [SEG-11]
nucleus_margin_um = 1.0
min_segments = 15        # any analysis setting; see the settings reference

[spec]   # facility-defined; none shipped
# lateral_width_nm_max = 260         # confocal
# improvement_lateral_min = 1.3      # pair
# ratio_lateral_max = 1.3            # measured / predicted

[tracking]
baseline_sessions = 20
```

## 6. The command line

The command is `mtwidget`; its sub-commands, options, and exit codes mirror
`psfwidget` [AUT-01].

```bash
# What is in a file: series, channels, roles, processing
mtwidget info cells_airyscan.czi --profile lsm980-mt.toml

# Analyse one field, record it, and write reports
mtwidget analyze cells_airyscan.czi --profile lsm980-mt.toml \
    --raw cells_airyscan_raw.czi --db mt.sqlite --out results/ --report html,pdf --xlsx

# Analyse a pair
mtwidget pair cells_confocal.czi cells_airyscan.czi --profile lsm980-mt.toml \
    --db mt.sqlite --out results/ --report html,pdf

# Compare all configurations measured in a period (CMP-06)
mtwidget compare --db mt.sqlite --since 2027-01-01 --until 2027-01-31 --out reports/

# Use bead results from PSFWidget (read-only)
mtwidget analyze ... --psf-db qc.sqlite

# Tracking, reports, automation, records: as psfwidget
mtwidget track status --db mt.sqlite
mtwidget track chart --db mt.sqlite --metric lateral_width_mean --out charts/
mtwidget report trend --db mt.sqlite --config lsm980/63x-oil-1.40/green/confocal --out reports/
mtwidget run --config mt-qc.toml
mtwidget approve results/2027/.../report.pdf --meaning reviewed --db mt.sqlite
mtwidget selftest --out iqoq/
```

Available now (M1–M4): `info`, `analyze`, `pair` (with `--report` and
`--xlsx`), `track` (list, status, chart, event, exclude, include, export,
backup, import, audit), `compare`, `report` (trend, comparison, audit),
`run`, `watch`, `check-config`, `approve`, `verify`, and `selftest`.

Options of `info` and `analyze`:

| Option | Meaning |
|---|---|
| `--profile FILE` | Microtubule profile (§5), or a PSFWidget instrument profile |
| `--series`, `--timepoint`, `--tile` | Which image in the file (default 0) |
| `--objective ID` | Objective of the instrument profile |
| `--set KEY=VALUE` | Metadata override, as in `psfwidget` (e.g. `channel.1.emission_nm=515`); recorded as entered by the user |
| `--tubulin N` (`--channel N`), `--nucleus N`, `--actin N` | Channel of a role, instead of the profile's roles, the emission, or the channel name [IMP-03] |
| `--processing ID` | Processing of the image: a profile processing id, `raw`, or a description [IMP-05] |
| `--no-hash` | Skip the SHA-256 of the files |

`analyze` and `pair` also take:

| Option | Meaning |
|---|---|
| `--db FILE` | Record the results in this results database (§9), created if new [TRK-01] |
| `--slide ID` | Slide id, instead of the profile's `[sample] slide_id` [TRK-04] |
| `--user NAME` | Name recorded with the results and in the audit log (default: the login name) |
| `--record-again` | Record a file again that is already in the database (same SHA-256, series, time point, tile, and channel); without it the earlier session is kept |
| `--fail-on-spec` | Exit with 3 if a spec limit failed |

Recording needs the instrument id (from the profile, or
`--set instrument_id=...`); without it nothing is written.

`analyze` also takes `--raw FILE` (and `--raw-series N`): the raw acquisition
of a processed image, on which saturation is then judged [IMP-07]. The raw
image must have the same size in z, y, and x as the processed one.
`--expected AXIAL,LATERAL` (µm) replaces the theoretical width,
`--setting KEY=VALUE` changes an analysis setting on top of the profile's
`[analysis]`, and `--out DIR` / `--overwrite` place the results.
`--psf-db FILE` links a PSFWidget results database and `--bead-window DAYS`
(default 30) sets how far the bead session may be from the cell image.

**Predicted widths and bead link.** `analyze` predicts the width of the
tubulin channel from PSFWidget's theory (METHOD §3) and reports measured /
predicted ratios [THE-01, THE-02]. When the image needs no prediction
(`--expected` given) and the metadata do not allow one, the results say so
and the analysis continues. With `--psf-db`, the bead session of the same
instrument, objective, channel preset, and modality closest in time to the
image (`acquired_utc`) is looked up [THE-03]: its bead FWHM, the width
predicted from it, and measured / bead-predicted ratios are reported. The
database is never written to: a snapshot is read. The image needs an
`instrument_id` (from the profile or `--set`) to be matched; with no
acquisition date the latest session is used and a note says so. For
processed SR data a note says that the prediction describes the optical PSF,
not the processed result.

**Spec limits.** Limits in the profile's `[spec]` (`lateral_width_nm_max`,
`axial_width_nm_max`, `ratio_lateral_max`, `ratio_axial_max`) are checked
and reported as pass or fail [THE-04]; without limits the spec status is
*no limits*.

**Output files.** `<stem>_segments.csv`, `_stations.csv`, `_field.csv`
(with `predicted_nm`, `ratio_predicted`, `bead_predicted_nm`, `ratio_bead`,
and `spec_status` for each metric), `_centrelines.csv`, `_profiles.csv`
(the measured average lateral profile, its fit, the predicted and the
bead-predicted profiles, for plotting [THE-05]), and `_run.json`, whose
`expectations` key holds the prediction, the bead session, and the checks.

**Pairs.** `mtwidget pair REFERENCE ENHANCED` analyses both images as
`analyze` does (each writes its own outputs) and compares them (§8). Both
images may be series of one file (`--reference-series`, `--enhanced-series`).
`--set` applies to both images, `--reference-set` and `--enhanced-set` to one
(e.g. `--enhanced-set resolution_enhancement=Airyscan`), and
`--reference-processing` / `--enhanced-processing` give each one's
processing. The pair rule is the profile's `[[pair]]` that both images fit,
or `--rule ID` (a side that does not fit is noted). Further options:
`--unpaired` (different fields), `--match-tolerance NM` (default 150),
`--match-coverage FRACTION` (default 0.7), `--max-signal-drop FRACTION`
(default 0.2). It writes `<reference stem>__<enhanced stem>_pair_segments.csv`
(one row per matched segment: widths and ratios on the common part, signal
per µm) and `_pair.json` (registration, improvement factors, unpaired ratios,
bleaching check, predicted improvement, spec checks, notes, inputs of both
images).

**How the tubulin channel is found.** The channel chosen with `--tubulin`;
else the profile's `tubulin` role, matched by PSFWidget channel preset,
index, or name; else the only channel; else the one channel whose emission
lies in 500–540 nm; else the one channel whose name suggests tubulin
(tubulin, BODIPY, FITC, 488, GFP). The nucleus and actin channels are found
the same way (DAPI 420–480 nm; actin 590–640 nm) and are optional. A role's
`emission_nm` in the profile replaces the instrument profile's, which is the
bead dye's. `mtwidget info` shows each channel's role and how it was found.

**Processing state.** `--processing` if given; else the first profile
`[[processing]]` rule whose `match` fits the image's resolution enhancement
(`"none"` for none) and modality; else *raw* when the metadata show no
enhancement, and *unknown* (with a warning) when they do. When the state
needs the raw image (`raw_required`, or unknown processing) and none is
linked, the results say that saturation was judged on processed data.

**Nuclei.** With `exclude_nucleus = true` in the profile's `[analysis]`,
segments over the nucleus (the DAPI channel's maximum projection, Otsu
threshold, dilated by `nucleus_margin_um`, default 1 µm) are rejected as
`masked` [SEG-11].

## 7. Understanding the results

### 7.1 Per segment

| Value | Meaning |
|---|---|
| Length | Measured length after trimming junction zones (µm) |
| Lateral / axial width | Median station FWHM (nm) and FWHM of the aligned average profile, each ± SE |
| Corrected width | Width with the labelled-microtubule size removed (METHOD §2), with the method |
| Peak, background, SNR, SBR | From the cross-sections |
| Integrated intensity | Area of the lateral cross-section (used for the bundle test); per ms if exposure is known |
| Tilt, depth | Inclination to the focal plane; height above the lowest filaments |
| Fit quality | Median R², fraction of stations accepted |

### 7.2 Why segments are rejected

| Reason | Meaning | What to do if too many |
|---|---|---|
| `junction` | Near a crossing or branch | Choose peripheral regions with fewer crossings |
| `short` | Shorter than the minimum after trimming | — |
| `curved` | Bends too sharply | — |
| `crowded` | Another filament too close | Choose sparser regions |
| `saturated` | A voxel at the saturation level | **Reduce laser power, gain, or exposure** |
| `low_snr`, `low_sbr` | Too little signal | Increase averaging or exposure (without saturating) |
| `bundle` | Too bright for a single microtubule | — (expected in some cells) |
| `width_outlier` | Width far from the others | Check for debris |
| `tilted` | Not parallel to the coverslip | — |
| `z_edge` | Focus near the first or last plane | Extend the z range |
| `masked` | Over the nucleus, border, or an excluded region | — |
| `poor_fit` | Cross-sections do not fit a Gaussian | Check processing artefacts (section 7.4) |
| `manual` | Excluded by a reviewer | — |

### 7.3 Field metrics

- **Lateral and axial width**: length-weighted mean with 95% CI (headline),
  median, SD, IQR of segment widths.
- **Measured / predicted** and **measured / bead-predicted** ratios.
- **Field dependence**: centre-to-edge width ratio; width change per µm depth.
- **Decorrelation resolution** (if enabled): an image-based resolution in nm.
- **Checks**: sampling (Nyquist), saturation fraction, processing artefacts.

### 7.4 Processed super-resolution data

Airyscan processing, NSPARC, Live-SR, and deconvolution sharpen images
non-linearly. The width of processed data describes optics **and**
processing, so compare only within one processing preset; the preset is part
of the configuration. Signs of over-processing (negative values, clipping at
zero, deep dark side lobes beside microtubules) are reported as a warning.

### 7.5 Expected values

For BODIPY FL at NA 1.40, ideal optics give about 170 nm laterally for
confocal (1 AU) and about 125 nm for image-scanning modes before processing;
real widths are usually 10–30% larger. See the table in [METHOD §3](../METHOD.md#3-predicted-widths-the-01).

### 7.6 Status

PASS, WARNING, FAIL, or NOT EVALUATED, as in PSFWidget. NOT EVALUATED means
too few accepted segments (default fewer than 15 or under 20 µm in total), or
no spec limits and no control limits yet.

## 8. Comparing modalities and instruments

- **Pairing** [CMP-01]: the profile's `[[pair]]` rules say what the reference
  and the enhanced image are (modality, enhancement, processing id, pinhole
  within 0.05 AU). Images more than `max_time_min` apart, or (when the stage
  position is known) more than `max_stage_distance_um`, are noted. Stage
  positions are not yet read from files.
- **Registration** [CMP-02]: the reference is resampled to the enhanced
  image's voxel size; the shift is found laterally on the maximum
  projections, then in 3D on the overlap, to 1/20 voxel. The shift, the
  correlation after registration, and the overlap are reported; under 50%
  overlap gives a warning.
- **Paired** (preferred) [CMP-03, CMP-04]: accepted segments match when
  their stations lie within 150 nm of the other's centreline over at least
  70% of the shorter one. Each matched segment's widths are medians over the
  common part, and its ratio is reference / enhanced. The improvement factor
  is the median ratio with a 95% bootstrap CI (2000 draws), the number of
  matched segments, a Wilcoxon signed-rank test of the log widths, the ratio
  of field means, and the predicted improvement (ratio of the predicted
  widths, §7.5). Fewer than 5 matched segments leave the pair NOT EVALUATED.
- **Unpaired** [CMP-05]: `--unpaired` compares the length-weighted mean
  widths of different fields, labelled *unpaired*, with a CI from two
  independent bootstraps and a Mann-Whitney test; the CI is wider.
- **Bleaching check** [CMP-07]: the signal per µm of filament (the
  cross-section's Gaussian volume over the voxel volume, which does not
  depend on resolution or sampling) of the second image over the first, on
  matched segments. A drop of more than 20% gives a warning. Detector gain
  and processing also enter this ratio, so watch it across sessions with the
  SOP's alternating order; with unknown acquisition times there is no check.
- **Spec limits**: `improvement_lateral_min` and `improvement_axial_min` in
  the profile's `[spec]` are checked on the improvement factor (on the
  unpaired ratio for unpaired images) [THE-04].
- **Cross-instrument comparison**: `mtwidget compare` or the comparison
  report puts all configurations measured on the slide in a period side by
  side with predicted and bead-predicted widths [CMP-06].

## 9. Tracking over time

Results go to MicrotubuleWidget's own results database, one SQLite file kept
on the local disk (a network share is refused; back it up there instead)
[TRK-01, NFR-12]. As in PSFWidget, nothing in it is ever changed or deleted:
corrections are new rows (an exclusion, an inclusion, an event), and every
change is in the audit log. A PSFWidget bead database cannot be used as the
results database; it is read with `--psf-db`.

Results are tracked per configuration: instrument, objective, channel,
modality, resolution enhancement, and processing [TRK-02]; pairs per pair of
configurations. The control engine is PSFWidget's (baselines from the first
20 valid sessions; Westgard rules 1₂ₛ, 1₃ₛ, 2₂ₛ, R₄ₛ, 4₁ₛ, 10ₓ; events and
re-baselining; exclusions with reasons) [TRK-03]. Two additions:

- **Slide changes** are events created automatically when the slide ID
  of an instrument changes; the status recommends new limits [TRK-04].
- **Signal level** is tracked as a covariate; a fall below 50% of baseline
  (`[tracking] signal_warning_fraction`) warns that the slide is fading
  [TRK-05].

```bash
mtwidget track list --db mt.sqlite                       # configurations and pairs
mtwidget track status --db mt.sqlite --profile lsm980-mt.toml [--fail-on-rejection]
mtwidget track chart --db mt.sqlite --metric lateral_width_mean --out charts/
mtwidget track event --db mt.sqlite --instrument lsm980 --kind service \
    --description "pinhole realigned" --rebaseline [--baseline-sessions 10]
mtwidget track exclude --db mt.sqlite --session 12 --reason "slide dried out"
mtwidget track include --db mt.sqlite --session 12 --reason "checked: fine"
mtwidget track export --db mt.sqlite --out all.csv       # every metric, long table
mtwidget track backup --db mt.sqlite --out /net/qc/mt-2027-01-31.sqlite
mtwidget track import site2.sqlite --db mt.sqlite [--dry-run]
mtwidget track audit --db mt.sqlite --since 2027-01-01 [--csv audit.csv]
```

`--instrument`, `--objective`, and `--channel` narrow `status` and `chart`.
`event --rebaseline` takes the new baseline from the next N sessions
(`--baseline-sessions`), a date range (`--baseline-range START END`), or
target values (`--target lateral_width_mean=190,6`). `backup` checks the copy
(integrity and row counts) and prints its SHA-256 [TRK-06]. `import` merges
another MicrotubuleWidget database: rows already present (by their UUID) are
skipped, so importing twice copies nothing. Charts need the `charts` extra
(`pip install "microtubulewidget[charts]"`).

`track status` shows the latest value of each tracked metric (`[tracking]
metrics`, default `lateral_width_mean`, `axial_width_mean`, `signal_level`;
for pairs `improvement_lateral`, `improvement_axial`) with its z-score, the
rules it broke, and the spec limit.

## 10. Reports and exports

| Report | Made by | Contents |
|---|---|---|
| Field (session) | `analyze --report` | Status; widths against predicted and bead-predicted; counts by reason; spec limits; latest Westgard status (with `--db`); overview with accepted segments green and rejected segments coloured by reason; width histograms; example cross-sections with fits; average profiles against predicted and bead-predicted; field dependence (width against focus depth and distance from the centre); sampling and saturation checks; a sample of the segment table; metadata with origins; provenance [REP-01] |
| Pair | `pair --report` | Status; improvement factors with CIs and tests; spec limits; registration; both images with matched segments; per-segment ratio plot; bleaching check; theory; matched segments; provenance [REP-02] |
| Trend | `report trend` | Per configuration and pair configuration: latest status of each tracked metric, every warning and rejection, events, Levey-Jennings charts, fading-slide warning [REP-03] |
| Comparison | `report comparison` | All configurations of a period side by side with predicted and bead-predicted widths; pair improvements [CMP-06] |
| Audit review | `report audit` | Audit entries of a period by action and user; exclusions, events, approvals, imports, backups [QA-06] |

```bash
mtwidget analyze cells.czi --profile lsm980-mt.toml --db mt.sqlite --out results/ \
    --report html,pdf --xlsx --facility "Imaging Facility" --logo logo.png
mtwidget report trend --db mt.sqlite --instrument lsm980 --since 2027-01-01 \
    --profile lsm980-mt.toml --out reports/ --report html,pdf
mtwidget report comparison --db mt.sqlite --since 2027-01-01 --until 2027-01-31 --out reports/
mtwidget report audit --db mt.sqlite --since 2027-01-01 --out reports/ --report pdf
```

Reports are self-contained HTML (figures embedded) and PDF (`--page-size
letter` or `a4`), built with PSFWidget's report styling; `--facility`,
`--logo`, and `--footer` brand them [REP-04, REP-07]. Each carries an
overall status (PASS, WARNING, FAIL, or NOT EVALUATED) and its provenance:
versions, settings, profile hashes, source names and hashes, operator, and
time [REP-06]. `report` writes HTML unless `--report` says otherwise.

`--xlsx` writes a workbook beside the report: for a field the sheets Field,
Segments, Stations, Profiles, and Inputs; for a pair Pair (matched
segments), Summary, and both images' segments. The CSV tables of §7 are
written in any case; centrelines are only in CSV.

Report files are named by `--report-template`, a path below `--out` with the
tokens `{instrument}`, `{objective}`, `{date}`, `{yyyy}`, `{mm}`, `{dd}`,
`{file_stem}`, `{series}`, `{session}`, and `{kind}` (default
`{file_stem}_s{series}_report` for fields, `{file_stem}_pair_report` for
pairs, `{kind}_{date}` for database reports). Existing files are never
overwritten: `_2`, `_3`, … is added [REP-05, QA-04].

## 11. Unattended runs

As PSFWidget's `run` and `watch`, with one addition: in a watch folder, the
confocal and SR images of a pair are analysed together once both have
arrived; a lone image waits `pair_wait` for its partner, then is analysed
alone and listed as an *orphan* in the run summary [AUT-02, AUT-03]. Images
that fit no pair rule are analysed at once.

```toml
# mt-qc.toml  (relative paths are relative to this file)
[database]
path = "C:/QC/mt.sqlite"            # local disk (NFR-12)
psf_database = "C:/QC/qc.sqlite"    # PSFWidget results, read-only

[output]
root = "//server/qc/mt-reports"
folder_template = "{instrument}/{yyyy}"
report_template = "{date}_{file_stem}_s{series}"
reports = ["html", "pdf"]
xlsx = true
page_size = "letter"                # or "a4"

[branding]
facility = "Light Microscopy Core"
logo = "logo.png"

[[watch]]
folder = "D:/QC/LSM980-MT"
profile = "profiles/lsm980-mt.toml"
patterns = ["*.czi"]
recursive = true
series = "all"                      # or [0, 2]
settle_seconds = 120                # unchanged this long before use
pair_wait = "2 hours"
set = ["immersion_ri=1.518"]        # metadata overrides for every file (as --set)
set_by_pattern = { "*_sr*" = ["resolution_enhancement=Airyscan"] }

[schedule]
ingest = "every 30 minutes"
trend_report = "weekly monday 07:30"
trend_days = 90
low_priority = true

[alerts]
status_file = "STATUS.json"         # in the output root
alert_file = "ALERT.txt"

[backup]
folder = "//server/qc/backups/mt"
schedule = "daily 22:00"
keep = 30
```

```bash
mtwidget check-config mt-qc.toml          # validate; lists folders, rules, schedules
mtwidget run --config mt-qc.toml          # run the due jobs once (Task Scheduler, cron)
mtwidget run --config mt-qc.toml --job backup --fail-on-alert
mtwidget watch --config mt-qc.toml        # or keep running, checking every minute
```

Schedules are PSFWidget's (`every 30 minutes`, `daily 22:00`,
`weekly monday 07:30`, `monthly 1 06:00`, `off`, or `cron …`). Each file or
pair is processed by the same code as `mtwidget analyze` and `mtwidget pair`,
with the configuration's database, reports, and branding, and is recorded as
`mtwidget-scheduler (<account>)` with the SHA-256 of the configuration file
[QA-01, QA-03]. Overrides in `set` and `set_by_pattern` are recorded as
entered by the user, as with `--set`; for pairs they apply to each side by
its file name.

Every file is processed on its own: an unreadable file is listed as an error
and the others continue. A changed file (new size or time) counts as new.
Under `<root>/_mtwidget/` are the run state, the lock against overlapping
runs (a lock older than 6 hours is removed), `mtwidget.log`, and a JSON
summary of every run. `STATUS.json` gives the latest status of every
configuration and pair configuration; `ALERT.txt` exists while a latest
result fails or a run had errors, and is removed when all is well. The
backup job copies the database with SQLite's backup, verifies the copy,
writes its SHA-256 next to it, and keeps the newest `keep` copies; the trend
job writes one trend report per instrument over the last `trend_days`.

## 12. Records, review, and approval (GLP)

Same as PSFWidget [QA-01 … QA-07]: every record carries user, host, and UTC
time; the database is append-only (updates and deletions are refused by the
database itself) with an audit trail.

```bash
# Sign a report: approve (default) or --reject, with the meaning of the signature
mtwidget approve results/2027/2027-01-15_cells_s0.pdf --db mt.sqlite --session 12 \
    --meaning "reviewed and approved" --comment "OK" --user "J. Smith"
# Check that a report is unchanged since it was signed
mtwidget verify results/2027/2027-01-15_cells_s0.pdf --db mt.sqlite
# Installation and operational qualification record
mtwidget selftest --out iqoq/
```

`approve` records the signature (who, when, meaning, SHA-256 of the report,
session or pair) in the database and in `<report>.signature.json`; a second
review is the next revision (`<report>.signature_2.json`) and never replaces
the first. `verify` exits 0 if an approval matches the report as it is now,
7 if not (unsigned, rejected, or changed). `selftest` checks the PSFWidget
version, the theory, width accuracy and reproducibility on synthetic fields,
the selection of bundles, tilted, and saturated segments, pairing, and the
records from TIFF to signed report; it writes a JSON IQ/OQ record with the
environment and a sign-off block, and exits 1 if any check fails.
`mtwidget report audit` writes the audit review report.

## 13. Python API

```python
from microtubulewidget.io import read_stack
from microtubulewidget.profiles import load_profile
from microtubulewidget.analysis import analyze_stack, analyze_pair
from microtubulewidget.tracking.store import ResultsDatabase

profile = load_profile("lsm980-mt.toml")
confocal = read_stack("cells_confocal.czi", profile=profile)
airyscan = read_stack("cells_airyscan.czi", profile=profile, raw="cells_airyscan_raw.czi")

field = analyze_stack(airyscan, profile=profile)
print(field.tubulin.lateral.mean_nm, field.tubulin.lateral.ci95_nm)

pair = analyze_pair(confocal, airyscan, profile=profile)
print(pair.improvement.lateral, pair.improvement.lateral_ci95)

with ResultsDatabase("mt.sqlite") as db:
    db.record(field)
    db.record_pair(pair)
```

## 14. Troubleshooting

| Symptom | Likely cause | Remedy |
|---|---|---|
| "Tubulin channel not found" | No role in the profile and no channel at 500–540 nm | Set `[roles] tubulin` or choose the channel |
| NOT EVALUATED: too few segments | Dense or crowded region, low signal, or saturation | Check rejection counts; choose peripheral regions; adjust acquisition |
| Many `saturated` | Too much laser, gain, or exposure | Re-acquire per SOP |
| Widths much larger than predicted | Undersampling, defocus, RI mismatch, dirty objective, wrong immersion | Check the sampling warning, bead results (PSFWidget), objective |
| SR width ≈ confocal width | SR processing off or not saved; wrong file paired | Check processing in the metadata table and the pair |
| Improvement factor > 2 | Strong deconvolution; over-processing warning | Check processing preset; see section 7.4 |
| "Saturation judged on processed data" | No raw file linked | Link the raw acquisition (`--raw`) |
| Pair not formed automatically | Stage moved, or time apart above `max_time_min` | Pair manually, or adjust the pair tolerances |
| "Incompatible PSFWidget version" | PSFWidget upgraded or downgraded separately | Install the version range in `requirements/` |

## 15. Reference

### 15.1 Trackable metrics

`lateral_width_mean`, `lateral_width_median`, `axial_width_mean`,
`axial_width_median`, `lateral_width_corrected`, `ratio_lateral_predicted`,
`ratio_axial_predicted`, `ratio_lateral_bead`, `ratio_axial_bead`,
`segments_accepted`, `length_accepted_um`, `snr_median`, `signal_level`,
`decorrelation_nm`, `width_centre_edge_ratio`, `width_depth_slope`; for
pairs: `improvement_lateral`, `improvement_axial`, `matched_segments`,
`bleaching_fraction`.

### 15.2 Exit status of commands

The same codes as PSFWidget (its user manual §13.1), applied to the
matching commands:

| Status | Meaning |
|---|---|
| 0 | success |
| 1 | `info --strict` / `analyze` / `pair`: not ready (missing metadata); `selftest`: a check failed |
| 2 | error (bad input, unreadable file, invalid profile or configuration, database error) |
| 3 | `analyze` or `pair` with `--fail-on-spec`: a spec limit failed |
| 4 | `track status --fail-on-rejection`: a latest session broke a rejection rule; `track restore-check`: the backup failed a check |
| 5 | `run --fail-on-alert`: an alert was raised |
| 6 | `run`: another run is in progress |
| 7 | `verify`: no signature matches the report |

### 15.3 References

See [PLAN.md §10](../PLAN.md#10-references) and [METHOD.md](../METHOD.md).
