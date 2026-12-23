# MicrotubuleWidget User Manual

**Status:** Draft v0.2, for the first release · **Date:** 2026-12-12

> This manual describes the software as built (milestones M1–M6), checked
> against it: every command line and option it shows is tested against the
> program (`tests/test_manual.py`), and the Python example of section 13 is
> run by the tests. It has been tested on synthetic data only; the facility's
> reference images (and the validation studies, VAL-01 … VAL-09) are still to
> come. Requirement IDs are given in brackets.

## Contents

1. [Introduction](#1-introduction)
2. [Installation](#2-installation) ([upgrading](#21-upgrading-an-existing-installation))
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

**For QC records, install a release with its validated pins** (the versions
the release was tested and qualified with), then run the self-test and sign
its IQ/OQ record [QA-05]:

```bash
python -m pip install -r validated-napari.txt microtubulewidget-X.Y.Z-py3-none-any.whl
mtwidget selftest --out qualification/
```

Both files are attached to each release on GitHub
(`requirements/validated-reports.txt` is the set without napari, for
unattended runs). The [release checklist](../RELEASE_CHECKLIST.md) lists the
steps around an upgrade.

If PSFWidget is already installed, the same environment is used; the
self-test fails with a clear message if the installed PSFWidget version is
not compatible [NFR-13]. PSFWidget's [install guide](https://github.com/CU-IBIF/PSFWidget/blob/main/docs/manual/INSTALL.md)
applies otherwise unchanged (Windows, macOS, Linux; scheduled tasks).

### 2.1 Upgrading an existing installation

Close napari first. Then, in the same environment (activate it as for the
first install):

```bash
python -m pip install -U "microtubulewidget[napari,reports] @ git+https://github.com/CU-IBIF/MicrotubuleWidget.git"
mtwidget --version
mtwidget selftest
```

`-U` (upgrade) fetches the latest `main` and, with it, the PSFWidget commit it
is pinned to. Use the same extras as for the first install. To install a
particular version or branch, add it to the URL, e.g.
`...MicrotubuleWidget.git@v1.0.0`.

If the self-test says the installed PSFWidget is not compatible (pip can
keep an older git install of the same version number), reinstall both:

```bash
python -m pip uninstall -y microtubulewidget psfwidget
python -m pip install "microtubulewidget[napari,reports] @ git+https://github.com/CU-IBIF/MicrotubuleWidget.git"
```

**For QC records**, upgrade to a release with its validated pins, as for the
first install, and qualify it again:

1. Back up each results database:
   `mtwidget track backup --db mt.sqlite --out mt-before-X.Y.Z.sqlite`.
2. Install the release:
   `python -m pip install -U -r validated-napari.txt microtubulewidget-X.Y.Z-py3-none-any.whl`.
3. Run `mtwidget selftest --out qualification/` and sign the IQ/OQ record [QA-05].
4. Open each database once with the new version (`mtwidget track list --db mt.sqlite`);
   a database is upgraded in place, and the upgrade is in its audit trail.
5. Read the release's `CHANGELOG.md`: where the computation of a tracked
   metric changed, add a tracking event (`mtwidget track event`) so that
   control charts show where the change came in.

Profiles, results databases, and reports from earlier versions keep working;
the changelog lists any exception.

## 3. Preparing and acquiring images

Follow the [acquisition SOP](ACQUISITION_SOP.md). In short:

- BPAE slide; measure the **BODIPY FL tubulin** channel (488 nm).
- **No saturation** in the tubulin channel; keep the raw SR data.
- Nyquist sampling: confocal ≤ 60 nm pixels, SR ≤ 40 nm; z step ≤ 150 / 120 nm.
- Flat peripheral cell regions with single, separated microtubules.
- Image each field in confocal **and** SR mode without moving the stage.
- Fixed settings and processing per configuration.

## 4. The napari GUI

Install with the `napari` extra (section 2), start `napari`, and open
*Plugins → MicrotubuleWidget*. There are four widgets: **Microtubule
analysis**, **Modality comparison**, **Microtubule tracking**, and
**Microtubule profile editor**. *File → Open Sample → MicrotubuleWidget*
opens a synthetic field (14 single microtubules and 2 bundles) for practice
[UI-06]. Dropping a microscope file on napari opens it in the analysis widget
[IMP-10].

The widgets run the same code as the command line (`mtwidget analyze`,
`compare`, `report`, `approve`), so a result is the same whichever way it was
made. Long steps (opening, analysing, comparing, recording, reports) run in a
worker thread: a progress bar is shown and napari stays responsive [UI-05].
The widgets add, update, and remove only their own layers, and leave other
layers alone [DEF-01].

### 4.1 Microtubule analysis [UI-01]

The widget has two panels of numbered tabs, used in order: the top panel
sets up the analysis (1–4), the bottom panel shows and records the result
(5–7). Drag the bar between the panels to resize them. After *Open* the top
panel moves to tab 2, and after *Analyse* the bottom panel shows tab 5.

**1. File.** Type or *Browse…* for the image file and, optionally, a
microtubule (or instrument) **profile**, the **raw file** of processed SR data
(saturation is then judged on it, IMP-07), and a PSFWidget **results
database** for the bead link (THE-05). *Open* reads the file; a file with
several series shows the series dialog [IMP-02], and *Change…* picks another
series. The channels appear as image layers at their physical voxel size, the
tubulin channel green and the nucleus blue. An empty `exclusion regions`
shapes layer is added on top.

**2. Metadata and channels.** *Tubulin* and *Nucleus* choose the channel
roles; "by profile" uses the profile's roles, else the emission wavelength
(500–540 nm for tubulin) or the channel name [IMP-03]. The table lists voxel
size, NA, immersion and sample indices, wavelengths, pinhole, modality, SR
mode, and processing. Edit a value to override it: overrides are shown in
**bold orange**, missing required values in *italic red*, and the *Origin*
column says whether a value came from the file, the profile, or you [IMP-05,
IMP-06]. Clear a cell to remove the override. The line below the table lists
what is still missing; *Analyse* is enabled once nothing is.

**3. Segmentation.** Test the segmentation on this field before analysing,
so that as many microtubules as possible are found; dim microtubules are the
usual loss [SEG-15]. The controls show the profile's values (or those of a
loaded settings file):

- *Line detector* (`line_detector`): how line-like structures are enhanced
  before thresholding.

  | Detector | Use it when |
  |---|---|
  | Hessian ridge (`hessian`, default) | Most images; fast, unbiased in width |
  | Frangi vesselness (`frangi`) | Spots or nuclear edges are taken for filaments |
  | Sato line filter (`sato`) | Curved microtubules break up |
  | Meijering neuriteness (`meijering`) | Thin, faint lines are missed |
  | Oriented elongated filters (`oriented`) | Dim, fairly straight microtubules are missed in noise |
  | Top-hat intensity (`tophat`) | Faint microtubules break into pieces |

- *Threshold k* (`threshold_k`): the mask keeps the line response above the
  median plus k robust standard deviations. Lower it to find dimmer
  microtubules, at the cost of more noise.
- *Hysteresis, low k* (`hysteresis_k`): also keep pixels above the lower k
  where they connect to pixels above the threshold, so that dim stretches of a
  microtubule stay with its bright ones. Must be below *Threshold k*.
- *Filter scales* (`ridge_scales`, multiples of the expected sigma),
  *Background scale* (`background_sigma_um`), *Relative threshold*
  (`relative_threshold`, keeps neighbours apart), *Minimum object*
  (`min_object_length_um`), and *Filter length* of the oriented detector
  (`line_elongation`, in widths).

*Preview* shows what the analysis would start from: the filament mask
(`segmentation preview: mask`, cyan) and the candidate segments
(`segmentation preview: segments`, one colour each), with their number and
total length. *Compare detectors* previews every detector with the same
threshold and lists, for each, the candidate segments, their length, the mask
objects, and the masked fraction, longest first; the first is shown. Select a
row and press *Use selected detector* (or double-click it). More length is
not always better: check in the preview layers that the extra segments are
microtubules and not noise or spots.

**Microtubules the segmentation misses** in a poor image can be drawn by hand
[SEG-16]: *Draw missed microtubules…* adds a `manual segments` layer; click
along each missed microtubule and double-click to end the path. At *Analyse*,
each drawn path is measured like a found segment (stations, fits, and the
same selection rules, so a badly placed path is rejected), replaces any found
segment it runs along, and is marked "drawn by hand" in the segment table and
the `manual` column of the segment table file. The result and the report then
**always** warn: "N segment(s) drawn by hand … the widths depend on the
user's tracing (SEG-16)". The drawn paths are recorded with the inputs
(`manual_segments_yx_px`), and `--manual-segments` repeats them (section 6).

**Saving settings** [SEG-17]: *Save settings…* writes every analysis setting
in use (the profile's, changed by the controls of tabs 3 and 4 and the text
box) to a TOML file; *Load settings…* reads one back on a later day or for
another field, and the controls show its values. A loaded file applies on top
of the profile until another is loaded. The file holds an `[analysis]` table
in the format of a profile's, so it can also be copied into a profile or given
to `mtwidget analyze --settings-file`. Results record the settings used and
the settings file's name and SHA-256.

**4. Analyse.** The selection controls show the profile's values (or the
defaults without one) and change them for this analysis:

- *Minimum segment length*: shorter segments are rejected as `short`
  (`min_length_um`) [SEG-03].
- *Minimum total length* and *Minimum segments*: the accepted length and
  number of segments the field needs for its widths to be evaluated
  (`min_length_total_um`, default 20 µm; `min_segments`, default 15)
  [SEG-14]. Lower them for sparse fields; the report records the values used.
- *Include curved microtubules*: measure segments however tightly they bend
  (`min_curvature_radius_um = 0`). Otherwise segments that bend more tightly
  than *Minimum bend radius* are rejected as `curved` [SEG-04]. Widths are
  always measured across the fitted centreline, but along a tight bend the
  profiles of neighbouring stations overlap, so check curved segments in the
  detail figure.

Other settings are typed as `name=value` pairs (for example
`min_snr=5 max_tilt_deg=15`), with the names of the profile's `[analysis]`
table (section 5), as for `--setting`; an unknown name is refused, and a
typed value wins over the controls. The profile gives the rest. To leave out an area, such as a cell edge or debris, draw rectangles or
polygons on the `exclusion regions` layer first: a region applies to every
plane, its stations are not measured, and it is recorded with the inputs of
the result [SEG-11]. Click *Analyse*.

**5. Results and review.** The summary gives the field status, the counts of
segments by reason (section 7.2), the lateral and axial field widths (mean
with 95% CI, median, IQR), the corrected width, the expected width, the spec
checks, and any warnings. The `segments` layer draws every centreline:
accepted green, rejected red, reviewed by hand orange; hover to see a
segment's number, status, and width. Each centreline follows the measured
depth of the microtubule: it is drawn on every z plane within half the
segment's axial width of it, so it is seen wherever the microtubule is, and a
tilted one moves across the field as you step through z. The table lists the
segments; click a column header to sort by it, and again to reverse the order. Click a
segment in the viewer or select rows in the table to see its detail figure:
the aligned cross-section with its fit, and the widths along the segment.
*3D view* switches napari to 3D.

To overrule the automatic selection, select segments, type a **reason** and
your name, and press *Exclude selected* or *Include selected* [SEG-12]. Only a
measured segment can be included. The summaries, status, expectations, and
warnings are recomputed at once, and each decision is kept with the segment
("excluded by WHO: reason (was STATUS)"). *Undo review* returns to the
automatic result.

**6. Record and report.** *Record in database* adds the (reviewed) field to
the results database of section 9; the same unreviewed file is not recorded
twice. *Write report* writes the field report (HTML, and PDF or XLSX if
ticked) to the report folder, with the database's tracking history if a
database is set (section 10). *Montage PNG* and *Montage TIFF* also write the
montage of every segmented microtubule as an image file (section 10).

**7. Review and approval.** Choose a written report, give the meaning of the
signature and an optional comment, and press *Approve* or *Reject*; *Check
signature* verifies an existing signature (section 12) [QA-02].

### 4.2 Modality comparison [UI-02]

The widget has the same two panels of tabs as the analysis widget: tabs 1–3
above, tabs 4–5 below.

1. **Images of one field.** Give the reference (e.g. confocal) and enhanced
   (e.g. Airyscan) files, a profile, and *Open both*. Both are shown, the
   reference magenta and the enhanced image green. **One file holding both**,
   such as an Airyscan file from ZEN with the confocal channels first and the
   Airyscan-processed channels after them: give it as the reference and leave
   *Enhanced* empty. When the file has two tubulin channels (by emission or
   name), the first becomes the reference and the second the enhanced image.
2. **Metadata.** Choose *Image* (reference or enhanced) to see and override
   that image's metadata, as in section 4.1, and its *Tubulin* channel. With
   one file, check each image's tubulin channel and set each image's modality
   and SR mode here: the file has one set of values for both.
3. **Compare.** The widget shows the profile's pair rule that fits the two
   images (by modality, SR mode, and processing) and lets you choose another
   [CMP-01]. Tick *unpaired* when the images are not of the same field: only
   the field means are then compared [CMP-05]. *Compare* analyses both images,
   registers them, and matches their segments [CMP-02, CMP-03].
4. **Results.** The enhanced image is shifted by the registration, so the two
   overlay; tick *side by side* to place it to the right instead. Matched
   segments are drawn in the colour of their image (magenta or green) and
   unmatched ones grey. The summary gives the lateral and axial improvement factors with 95%
   CI, the number of matched segments, the paired test, the bleaching check,
   and the predicted improvement; the ratio plot shows each matched segment's
   reference width against its enhanced width, with the line of equal width.
5. **Record and report.** *Record pair in database* stores both fields and the
   pair; *Write report* writes the pair report.

### 4.3 Microtubule tracking [UI-03]

Give the results database (and optionally a profile, for its spec limits) and
press *Load*. The list shows every configuration (instrument, objective,
channel, modality, SR mode, processing) and every pair of configurations,
with its number of results and its worst current Westgard state. Choose one
and a **metric** to see its Levey-Jennings chart (as PSFWidget's). Hover over
a point to see the result, click to select it, and *Exclude selected* or
*Include selected* with a reason [TRK-03]. *Add event now* records a service,
slide change, processing change, or other event, optionally starting new
control limits [TRK-05]. *Save chart…* writes the chart as PNG, SVG, or PDF.

### 4.4 Microtubule profile editor [UI-04]

The editor shows a profile as TOML text. *New* starts from a commented
template, *Open…* reads a profile, *Check* validates it (including the
instrument profile it refers to) and summarises it, and *Save* or *Save as…*
write it, but only when it is valid; an invalid profile is never saved. The
instrument profile is edited with PSFWidget's editor.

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
line_detector = "hessian"  # hessian, frangi, sato, meijering, oriented, tophat [SEG-15]
# hysteresis_k = 2.0     # keep dim stretches connected to bright ones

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

# Repeat an analysis with settings saved in the analysis widget
mtwidget analyze cells.czi --profile lsm980-mt.toml --settings-file mt-settings.toml

# Use bead results from PSFWidget (read-only)
mtwidget analyze ... --psf-db qc.sqlite

# Tracking, reports, automation, records: as psfwidget
mtwidget track status --db mt.sqlite
mtwidget track chart --db mt.sqlite --metric lateral_width_mean --out charts/
mtwidget report trend --db mt.sqlite --instrument lsm980 --objective 63x-oil-1.40 --out reports/
mtwidget run --config mt-qc.toml
mtwidget approve results/2027/.../report.pdf --meaning reviewed --db mt.sqlite
mtwidget selftest --out iqoq/
```

Commands: `info`, `analyze`, `pair` (with `--report` and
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
A raw Airyscan CZI from ZEN has an H (phase) axis: only phase H1 is read,
which holds the confocal and Airyscan sum channels, and the metadata warns of
it. A raw Airyscan detector channel keeps only part of its data at H1, so
measure widths on the file that ZEN's Airyscan Processing writes, and judge
saturation on the sum channel (IMP-01, IMP-07).
`--expected AXIAL,LATERAL` (µm) replaces the theoretical width,
`--setting KEY=VALUE` changes an analysis setting on top of the profile's
`[analysis]`, and `--out DIR` / `--overwrite` place the results.
`--settings-file FILE` applies settings saved in the analysis widget (or any
file with an `[analysis]` table) on top of the profile; `--setting` still
changes them [SEG-17]. `--manual-segments FILE` adds microtubules drawn by
hand: a JSON list of paths of `[y, x]` pixel vertices, or a result's
`_run.json`, whose recorded paths are then repeated; the result warns of them
[SEG-16].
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
`spec_status`, and the light settings below for each metric), `_centrelines.csv`, `_profiles.csv`
(the measured average lateral profile, its fit, the predicted and the
bead-predicted profiles, for plotting [THE-05]), and `_run.json`, whose
`expectations` key holds the prediction, the bead session, and the checks.

**Exposure and laser power** [IMP-12]. The tubulin channel's light settings
are stored with every result and shown by `mtwidget info`, in the reports, and
in the exports, under the names `exposure_ms`, `dwell_us`, `accumulation`,
`detector_gain`, and `laser_power`:

| File | Exposure | Laser power |
|---|---|---|
| ND2, and OME-TIFF exported by NIS-Elements | Camera exposure, or dwell time | `Power` of the laser line that is on for the channel; not found in AX/AX R files |
| CZI | Dwell time; camera exposure is not read | Intensity of the channel's laser line, where ZEN gives it in % |
| LIF | Dwell time and accumulation | Intensity of the channel's laser line (%) |
| Other OME-TIFF | Exposure time of the planes | 100% less the attenuation of the channel's light source |
| Other TIFF | — | — |

Laser power is the setting shown by the instrument's software, not the power
at the sample, so compare it only on one instrument. A value stays blank ("not
recorded" in reports) when the file does not state it or leaves open which
value belongs to the channel; it is never estimated. Detector gain is not read
from files. Enter a missing value with `--set`, for example
`--set channel.1.laser_power=2`, in the metadata table, or in the instrument
profile; its origin is then `user` or `profile`. Results recorded by earlier
versions stay blank.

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
| Integrated intensity | Area of the lateral cross-section (used for the bundle test), in counts; not divided by the exposure |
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
too few accepted segments (default fewer than 15 or under 20 µm in total;
both can be set in the *Analyse* tab), or
no spec limits and no control limits yet.

## 8. Comparing modalities and instruments

The two images may be two files, two series of one file, or two channels of
one file, e.g. an Airyscan file with confocal (C1–C3) and Airyscan-processed
(C4–C6) channels:

```bash
mtwidget pair airyscan-processed.czi --reference-tubulin 1 --enhanced-tubulin 4 \
    --profile lsm980-mt.toml --enhanced-set resolution_enhancement=Airyscan
```

Channel numbers count from 0. `--reference-set` and `--enhanced-set` give each
image its own metadata (modality, SR mode, pinhole).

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
| Field (session) | `analyze --report` | Status; widths against predicted and bead-predicted; counts by reason; spec limits; latest Westgard status (with `--db`); overview with accepted segments green and rejected segments coloured by reason; width histograms; segment montage (up to 64 segments, accepted first); example cross-sections with fits; average profiles against predicted and bead-predicted; field dependence (width against focus depth and distance from the centre); sampling and saturation checks; exposure and laser power; a sample of the segment table; metadata with origins; provenance [REP-01] |
| Pair | `pair --report` | Status; improvement factors with CIs and tests; spec limits; registration; both images with matched segments; per-segment ratio plot; bleaching check; exposure and laser power of both images; theory; matched segments; provenance [REP-02] |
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

**Segment montage.** The field report shows every segment as a tile cropped
from the maximum projection on the field's grey scale, accepted segments
first: the centreline coloured by status, the segment number, and its width
(accepted) or the reason it was rejected; "(drawn)" marks segments drawn by
hand. It shows at a glance which microtubules were measured and why the
others were not. `--montage png,tif` (or *Montage PNG* / *Montage TIFF* in the
analysis widget) also writes it as image files beside the report,
`<report name>_montage.png` and `.tif` (RGB), with every segment; `pair`
writes one per image (`_reference_montage`, `_enhanced_montage`) [REP-01].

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

`microtubulewidget.api` gathers what scripts need [UI-07]. Its functions run
the same code as the command line and the GUI, so the results agree. The API
reference (built with `python tools/build_api_docs.py`, published with the
documentation) lists every public module and name.

**One call per field or pair.** Metadata the file lacks is given with
PSFWidget's override keys, as `--set` does; a file that still lacks a needed
value raises `NotReadyError`, which names what is missing.

```python
from microtubulewidget.api import ResultsStore, analyze_file, analyze_pair

field = analyze_file(
    "cells_airyscan.czi",
    profile="lsm980-mt.toml",
    raw="cells_airyscan_raw.czi",  # saturation judged on the raw data
    settings={"min_snr": 5},  # on top of the profile's [analysis]
)
lateral = field.result.lateral  # Summary in nm: mean, ci95_low, ci95_high, median, …
print(field.result.status, lateral.mean, "nm")
print(field.expectations)  # predicted widths, ratios, spec checks

pair = analyze_pair("cells_confocal.czi", "cells_airyscan.czi", profile="lsm980-mt.toml")
print(pair.pair.lateral.factor, pair.pair.lateral.ci_low, pair.pair.lateral.ci_high)
```

**Step by step.** `FieldSession` is what the analysis widget uses: open,
override, analyse, review, record, report, approve.

```python
from microtubulewidget.api import FieldSession

session = FieldSession()
session.open("cells.czi", profile="lsm980-mt.toml")
session.set_value("channel.1.excitation_nm", "488")  # an override, as --set
print(session.problems())  # empty when ready
done = session.analyze()
session.decide(7, accept=False, reason="crosses another filament", reviewer="AB")
session_id = session.record("mt.sqlite", user="AB")
(report,) = session.write_report("reports", formats=("html",), database="mt.sqlite")
session.approve(
    report, "mt.sqlite", approved=True, meaning="reviewed and approved", comment="", reviewer="AB"
)
```

`PairSession` does the same for two images (`.reference`, `.enhanced`,
`.compare()`), and `TrackingSession` reads the control charts of a database
(`.load()`, `.series()`, `.set_excluded()`, `.add_event()`). `ResultsStore`
opens the results database directly; `analyze_volume` analyses a NumPy array
with a known voxel size, without a file.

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
| 1 | `info` / `analyze` / `pair`: not ready (missing metadata); `selftest`: a check failed |
| 2 | error (bad input, unreadable file, invalid profile or configuration, database error) |
| 3 | `analyze` or `pair` with `--fail-on-spec`: a spec limit failed |
| 4 | `track status --fail-on-rejection`: a latest session broke a rejection rule; `track restore-check`: the backup failed a check |
| 5 | `run --fail-on-alert`: an alert was raised |
| 6 | `run`: another run is in progress |
| 7 | `verify`: no signature matches the report |

### 15.3 References

See [PLAN.md §10](../PLAN.md#10-references) and [METHOD.md](../METHOD.md).
