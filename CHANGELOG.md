# Changelog

## Unreleased

### Added
- Exposure and laser power (IMP-12): the exposure, pixel dwell time,
  accumulation, detector gain, and laser power of the tubulin channel are
  stored with every result and shown by `mtwidget info`, in the field and pair
  reports, in `_field.csv`, `_run.json`, the workbook, and `track export` (new
  columns at the end). Laser power is read from ND2, LIF, CZI, and OME-TIFF
  files where they state it for the channel, else left blank. The results
  database stays at version 1: nothing is migrated, and results recorded
  before are blank.
- Segmentation test before analysis (SEG-15): a *Segmentation* tab in the
  analysis widget (tabs are now 1–4 above and 5–7 below) previews the filament
  mask and candidate segments of the current settings, and compares six line
  detectors on the field: Hessian ridge (default), Frangi, Sato, Meijering,
  oriented elongated filters, and top-hat (`line_detector`), with optional
  hysteresis thresholding (`hysteresis_k`) to keep dim stretches. Also
  `microtubulewidget.analysis.preview_segmentation` and `compare_detectors`.
- Microtubules drawn by hand (SEG-16): paths on a *manual segments* layer, or
  `--manual-segments FILE`, are measured and selected like found segments,
  replace found segments they run along, are marked (`manual` column in the
  segment table file, "drawn by hand" in the widget), are recorded with the
  inputs, and always give a warning in the result and report.
- Saved analysis settings (SEG-17): *Save settings…* / *Load settings…* in the
  analysis widget and `mtwidget analyze --settings-file FILE` (TOML with an
  `[analysis]` table, as in profiles); results record the file's name and
  SHA-256.
- Segment montage (REP-01): the field report shows every segment (up to 64,
  accepted first) cropped from the projection, with its centreline, number,
  and width or rejection reason; `--montage png,tif` and the widget's
  *Montage PNG* / *Montage TIFF* also write it as image files with every
  segment (one per image for `pair`). `report.figures.montage_png` and
  `montage_image`.

### Changed
- Deployment: MicrotubuleWidget runs on an analysis workstation away from the
  microscopes instead of on each acquisition PC (UN-09, NFR-12; facility
  decision of 2026-12-22). The analysis is unchanged.
- The analysis widget has two panels of tabs: 1–3 (file, metadata, analyse)
  above and 4–6 (results, record, approval) below (UI-01). The comparison
  widget has the same panels: 1–3 (images, metadata, compare) above and 4–5
  (results, record and report) below (UI-02).
- The *Analyse* tab sets the minimum segment length, the minimum total length
  and number of segments for an evaluated field, and the minimum bend radius,
  with an option to include curved microtubules (SEG-03, SEG-04, SEG-14).
- Comparisons of two channels of one file, e.g. an Airyscan file with
  confocal and Airyscan-processed channels (CMP-01): `mtwidget pair FILE
  --reference-tubulin N --enhanced-tubulin M`, `analyze_pair(file,
  reference_tubulin=N, enhanced_tubulin=M)`, and in the comparison widget an
  empty *Enhanced* field, with each image's tubulin channel chosen in the
  Metadata tab (or the file's two tubulin channels taken in order).
- README and manual §2.1: how to upgrade an existing installation.
- The segment table sorts by any column, ascending or descending, by value.
- Segment centrelines follow the microtubule through the stack: each is drawn on
  every z plane within half its axial width of its measured depth, at the
  image's voxel size, instead of on the one or two planes nearest its focus.

### Fixes

- napari 0.10: a task that failed in a widget also raised a `TypeError`
  (`create_worker.<locals>.<lambda>() takes 2 positional arguments but 3 were
  given`) that hid the real error; widgets now start their workers without
  `create_worker`, and the error is shown once.
- Raw Airyscan CZI files (with an H, phase, axis) open: PSFWidget is pinned to
  commit `9c0f285e` (`0.0.1.dev75`, now the least supported version), which
  reads phase H1 and warns that only H1 was read (IMP-01).

### M6 (documentation, release, validation)

- `microtubulewidget.api`: `analyze_file` and `analyze_pair` analyse files in
  one call (`NotReadyError` names missing values); the sessions,
  `ResultsStore`, `review`, and the core types are re-exported (UI-07).
- API reference with pdoc (`tools/build_api_docs.py`, `docs` extra), built in
  CI and published to GitHub Pages from `main`.
- Release workflow, validated dependency pins (`requirements/`), and a
  release checklist; CI builds the packages and runs the self-test from the
  pins.
- Validation protocol drafts VAL-01 … VAL-09 and a GUI test script;
  `tools/manual_comparison.py` (VAL-01) and `tools/repeatability.py`
  (VAL-03).
- The user manual describes the software as built; tests check its command
  lines, options, and Python example against the program. Fixed in the
  manual: `report trend` takes `--instrument`/`--objective`, not
  `--config`; `info` has no `--strict`.

### M5 (napari GUI)

- **Microtubule analysis** widget (UI-01): file, series, profile, raw file,
  and PSFWidget database; channel roles; metadata table with overrides in
  bold orange and missing values in italic red; settings; drawn exclusion
  regions (SEG-11); segments in 3D coloured by status; segment table and
  detail figure; manual review with reason and reviewer (SEG-12); record,
  reports, approval and signature check.
- **Modality comparison** widget (UI-02): suggested pair rule, unpaired
  option, registered overlay or side by side, matched segments, ratio plot,
  record, report.
- **Microtubule tracking** widget (UI-03): configurations and pairs with
  their Westgard state, interactive Levey-Jennings charts, exclusions,
  events, chart export.
- **Microtubule profile editor** (UI-04): template, validation, no saving of
  an invalid profile.
- Long steps run in worker threads (UI-05); synthetic sample field under
  *File → Open Sample* (UI-06); a dropped file opens in the analysis widget.
- `review` module: include or exclude segments and recompute the field;
  segments excluded by hand have the status `excluded_by_reviewer`.
- Qt-free sessions (`napari.session`, `napari.tracking_session`) hold the
  GUI's logic and run the same code as the command line.
- `segment.masks.region_mask` and `cli.analyse(args, regions)`: polygons not
  to measure, recorded with the inputs as `excluded_regions_yx_px`.
- `gui-test` extra and a GUI job in CI (pytest-qt on a virtual display, own
  coverage gate).
- Fixed: with `settle_seconds = 0`, a watched file stamped a few
  milliseconds ahead of the clock was skipped as "still being written"
  (Windows, Python 3.12).

### M4c (automation and GLP)

- `mtwidget run`, `watch`, and `check-config` with a TOML automation
  configuration: watch folders with pairing (a lone pair member waits
  `pair_wait`, then is analysed alone as an orphan), metadata overrides per
  folder and per file pattern, trend reports, verified backups with
  retention, `STATUS.json` and `ALERT.txt`, a lock against overlapping runs,
  and a log and summary of every run (AUT-02, AUT-03).
- `mtwidget approve` and `verify`: signed reports with revisions, in the
  database and in `<report>.signature.json` (QA-02).
- `mtwidget selftest`: IQ/OQ checks and record (QA-05).
- Fixed: the results database's folder is created when it does not exist.

### M4b (reports and workbooks)

- `analyze --report html,pdf` and `pair --report`: field and pair reports
  with figures (overview by rejection reason, histograms, cross-sections,
  profiles, field dependence; registered pair, ratio plot), status, and
  provenance (REP-01, REP-02, REP-06). `--xlsx` writes a workbook (REP-04).
- `mtwidget report trend|comparison|audit` (REP-03, CMP-06, QA-06).
- File-name templates (`--report-template`) and no overwriting (REP-05);
  page size and branding (`--facility`, `--logo`, `--footer`; REP-07).
- Optional `reports` extra (matplotlib, reportlab, openpyxl).

### M4a (results database and tracking)

- Results database (`microtubulewidget.tracking`): MicrotubuleWidget's own
  append-only SQLite file with sessions, field metrics, segments, pairs,
  events, exclusions, approvals, and an audit log (TRK-01, TRK-02, QA-06).
  Network shares are refused (NFR-12); a PSFWidget database is recognised
  and refused.
- `analyze` and `pair` take `--db`, `--slide`, `--user`, `--record-again`,
  and `--fail-on-spec` (exit 3). A file already recorded is not recorded
  twice.
- A slide change of an instrument adds an event (TRK-04); a low signal
  level warns of a fading slide (TRK-05).
- `mtwidget track` (list, status, chart, event, exclude, include, export,
  backup, import, audit) on PSFWidget's control engine (TRK-03, TRK-06);
  `mtwidget compare` (CMP-06).
- `[tracking]` gains `metrics`, `rules`, and `signal_warning_fraction`;
  `baseline_sessions` must be at least 5, as in PSFWidget.
- Optional `charts` extra (matplotlib).

### M3b (modality comparison)

- `mtwidget pair REFERENCE ENHANCED`: analyses both images, registers them,
  matches segments, and reports improvement factors (CMP-01 … CMP-05,
  CMP-07). Writes `_pair_segments.csv` and `_pair.json` beside each image's
  outputs. `--unpaired` compares field summaries of different fields.
- `compare` package: pair rules and automatic pairing by time and stage
  position; 3D registration with scale and sub-voxel shift; segment matching
  on the common part; median improvement factor with bootstrap CI and
  Wilcoxon test; unpaired ratio; bleaching check on the signal per µm.
- Spec limits `improvement_lateral_min` and `improvement_axial_min`.
- `synthetic.make_pair` (SYN-PAIR).
- SR images are analysed at the scale of their ISM width rather than the
  confocal width.

### M3a (predicted widths, bead link, spec limits)

- Predicted widths (THE-01): PSFWidget's 3-D model PSF projected along the
  filament (LSF) and convolved with the tube; image-scanning modes from the
  ISM widths. Measured / predicted ratios (THE-02), with a note for
  processed data.
- Bead link (THE-03): `analyze --psf-db` reads a PSFWidget results database
  through a read-only snapshot and uses the closest bead session of the same
  configuration within `--bead-window` days (default 30).
- Spec limits from the profile's `[spec]` with pass/fail (THE-04).
- New output `<stem>_profiles.csv` (THE-05) and field columns
  `predicted_nm`, `ratio_predicted`, `bead_predicted_nm`, `ratio_bead`,
  `spec_status`; `expectations` in the run record.
- `analyze` continues without a prediction when `--expected` is given.
- METHOD §3: table recomputed with the LSF (narrower laterally, wider
  axially than the PSF).

### M1 (import and profiles)

- Microtubule profiles (`microtubulewidget.profiles`, IMP-09): strict TOML
  schema referring to a PSFWidget instrument profile; sample and tube model,
  channel roles, processing rules, modality pairs, analysis settings, spec
  limits, tracking; SHA-256 recorded.
- Channel roles (IMP-03), processing state with its source and a warning for
  unknown processing (IMP-05), raw-image links for the saturation check
  (IMP-07), nucleus exclusion from the DAPI channel (SEG-11).
- `mtwidget info`; `analyze` takes microtubule profiles, `--tubulin`,
  `--nucleus`, `--actin`, `--processing`, and `--raw`; the run record holds
  roles, processing, metadata with sources, and profile hashes.
- napari reader (IMP-10): channels as layers named and coloured by role.
- Only the measured channel needs complete optics metadata.

### M2 (segmentation and widths, synthetic data)

- Filament segmentation: ridge filter on the focus projection, robust
  threshold, skeleton graph with junction zones and segment centrelines
  refined through the measured centres (SEG-01, SEG-02).
- Cross-sections every 100 nm from pixel centres, Gaussian fits laterally
  and axially, segment and field summaries (MET-01 … MET-07).
- Selection with recorded reasons: saturation, length, curvature, focus at
  the stack edge, tilt, crowding and junctions per station, fit quality,
  SNR/SBR, bundles, width outliers; NOT EVALUATED fields (SEG-03 … SEG-14).
- `mtwidget analyze`: command line analysis of a file, writing CSV tables
  and a JSON run record (AUT-01, REP-04).
- `tools/width_accuracy.py` and `docs/validation/width_accuracy.md`:
  NFR-01 and NFR-02 met on synthetic fields.
- METHOD and PLAN amended for the 2D focus projection, reason order and
  per-station crowding.

### M0 (foundation)

- Project scaffold mirroring PSFWidget: versions from git, ruff, mypy,
  pre-commit, CI on three OSes, requirement markers, traceability tool with
  user needs, licence check.
- PSFWidget pinned as a dependency, with a run-time compatibility check
  (`microtubulewidget.compat`, NFR-13) and an inventory of the API used.
- Labelled-microtubule model (`microtubulewidget.theory`, MET-08).
- Synthetic microtubule fields with ground truth (`microtubulewidget.synthetic`,
  T0.4), including bundles, tilted and saturated filaments, and pairs.
- Status document, licence audit, data request for reference images.

### Plan

- Project plan, V&V plan, measurement method, traceability matrix, draft user
  manual, draft acquisition SOP, and draft example profiles for review (M0).
