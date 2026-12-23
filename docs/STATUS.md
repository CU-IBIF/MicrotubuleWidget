# MicrotubuleWidget: Status and Outstanding Items

**Date:** 2026-12-12 · **Milestone:** M0 done except reference data and plan approval; M1–M6 done on synthetic data, except the parts that need reference files, the facility's approvals, and the validation studies
**Plan:** [PLAN.md](PLAN.md) §5–6 · **V&V:** [VV_PLAN.md](VV_PLAN.md)

## 1. M0 tasks

| Task | Status | Notes |
|---|---|---|
| T0.1 Scaffolding | **Done** | `pyproject.toml` (hatchling + hatch-vcs versions from git), src layout, ruff, mypy (strict), pre-commit, CI (lint, types, traceability, licences; tests on Windows, macOS, Linux × Python 3.12–3.14; a report-only job against PSFWidget `main`), requirement markers (`@pytest.mark.req`, `--req-report`), `tools/traceability.py` (now with the user-needs column), coverage gate 85% |
| T0.2 PSFWidget dependency | **Done** | Pinned to PSFWidget commit `9c0f285e` (no release yet); supported range checked at run time (`microtubulewidget.compat`, NFR-13); API inventory and upstream requests in [PSFWIDGET_API.md](PSFWIDGET_API.md). Clean install from the pin verified |
| T0.3 Reference data | **Waiting on facility** | List of wanted files in [tests/data/README.md](../tests/data/README.md), per the [acquisition SOP](manual/ACQUISITION_SOP.md) |
| T0.4 Synthetic generator | **Done** | `microtubulewidget.synthetic`: worm-like-chain and straight filaments, labelled-tube fluorophores, Gaussian PSF (or widths from PSFWidget's theory), camera model; bundles, tilted, saturated filaments; pairs from the same filaments. Rendered noise-free profiles match the ground truth within 0.2% (measured 0.02%) |
| T0.5 Licence audit | **Done** | [LICENSE_AUDIT.md](LICENSE_AUDIT.md): 0 violations; `scikit-image` adopted, `skan` not |
| Plan approval | **Open** | PR #1; open questions in PLAN §8 |

Also delivered early, because the generator's ground truth needs it: the
labelled-microtubule model (MET-08 part of T3.5): projected shell, convolved
width, quadrature correction (`microtubulewidget.theory`).

## 2. M0 exit criteria

| Criterion | State |
|---|---|
| CI green on 3 OSes | Configured; first run on this pull request |
| Synthetic generator with ground truth | Met |
| ≥ 1 paired reference set per instrument | **Not met**: waiting for T0.3 data |
| Requirements baselined (plan approved) | **Not met**: plan under review |

## 3. M2 (segmentation and widths)

Started ahead of M1 on synthetic data, as planned.

| Task | Status | Notes |
|---|---|---|
| T2.1 Ridge filter, threshold [SEG-01] | **Done** | 2D Hessian filter on the focus projection (METHOD §4 step 2 gives the reason); robust automatic threshold with a local relative floor; saturated pixels join the mask |
| T2.2 Skeleton graph, centrelines [SEG-02] | **Done** | Junctions by crossing number, spur pruning with end markers, branch-labelled junction zones; two-pass sub-pixel centrelines |
| T2.3 Selection filters [SEG-03 … SEG-10, SEG-13, SEG-14] | **Done** | Per-station crowding, reason order in METHOD §4 step 7. SEG-11 takes a user exclusion mask; the nucleus mask (DAPI) waits for M1 channel roles |
| T2.4 Manual review [SEG-12] | **Done** | `review`: include or exclude segments with reason and reviewer, summaries and expectations recomputed; in the analysis widget (M5) |
| T3.1–T3.4 Cross-sections, fits, summaries [MET-01 … MET-07] | **Done** | Pixel-centre lateral profiles, axial fits, aligned-profile fit, length-weighted bootstrap summaries |
| T3.8 Accuracy study [NFR-01, NFR-02] | **Done (synthetic)** | [validation/width_accuracy.md](validation/width_accuracy.md): segment bias ≤ 0.5% for 98–392 nm lateral and 302–901 nm axial; 97.6% of valid segments accepted, 96.5% of defects rejected correctly (18 fields) |
| CLI `mtwidget analyze` [AUT-01 subset, REP-04] | **Done** | Reads files through PSFWidget, expected width from its theory, writes segment, station, field and centreline CSVs and a run record; exit codes as PSFWidget |

**M2 exit:** NFR-01 and NFR-02 met on synthetic data; CLI writes CSV. The
first look at real data waits for T0.3.

Known limitation: a crossing filament that merges into a segment's end as
a T is sometimes not seen (about 3% of crossing segments in the study).

## 4. M1 (import and profiles)

| Task | Status | Notes |
|---|---|---|
| T1.1 Channel roles [IMP-03] | **Done** | `microtubulewidget.acquisition`: user choice, profile roles (PSFWidget preset, index, or name), emission window (tubulin 500–540 nm), channel name; nucleus and actin optional. The profile's role emission (cell dye) replaces the bead dye's |
| T1.2 Processing metadata [IMP-05] | **Partly done** | Processing state from the user, the profile's `[[processing]]` rules, or the metadata, with its source; unknown processing on an enhanced image warns. **Not done:** reading vendor processing parameters (Airyscan strength and 2D/3D, NSPARC, Live-SR, deconvolution records) from CZI/ND2, which needs the reference files to see where they are stored |
| T1.3 Raw links [IMP-07], hashes [IMP-08] | **Done (synthetic)** | `analyze --raw`: saturation judged on the raw image's detector counts; both files' SHA-256 recorded. A note in the results when saturation was judged on processed data. The raw image must match the processed one voxel for voxel; whether Airyscan, NSPARC, and Live-SR raw files do is checked on the reference set |
| Exposure and laser power [IMP-12] | **Done (vendor text and XML snippets)** | `microtubulewidget.light`: laser power per channel from ND2, LIF, CZI, and OME-TIFF, and exposures that differ between channels; dwell time and accumulation come from PSFWidget. Stored in the session's inputs, so the database stays at version 1. **To check on the reference files (T0.3):** that the values match the acquisition software. **Left blank:** laser power of AX/AX R files, camera exposure of CZI files (unit not certain) and of LIF files |
| T1.4 Microtubule profiles [IMP-09] | **Done** | `microtubulewidget.profiles`: strict TOML schema referring to a PSFWidget instrument profile; sample and tube model, roles, processing, pairs, analysis settings, spec limits, tracking. Profile and instrument-profile SHA-256 in the run record (QA-03). The three example profiles validate |
| T1.5 napari reader [IMP-10] | **Done** | Channels as image layers, named and coloured by role, scaled to the voxel size; dropping a file on napari opens it in the analysis widget (M5). **Tiled analysis [IMP-11]:** not started (Should) |
| Command line | **Done** | `mtwidget info` (series, metadata with sources, roles, processing, readiness) and `analyze` with `--profile`, `--tubulin`/`--nucleus`/`--actin`, `--processing`, `--raw` |
| Nucleus exclusion [SEG-11] | **Done** | From the DAPI channel when the profile sets `exclude_nucleus` |

**M1 exit** ("all formats and processing states load with correct metadata
and origins on the reference set; profiles validate"): profiles validate;
the reference-set part waits for T0.3.

Readiness: PSFWidget's `problems()` asks for the optics of every channel; only
the measured channel's are now required (`analysis_problems`), as a nucleus
channel without an emission wavelength need not block the analysis.

## 5. M3 (predicted widths, bead link, comparison)

| Task | Status | Notes |
|---|---|---|
| T4.1 Predicted widths [THE-01, THE-02] | **Done** | `theory.predict`: PSFWidget's 3-D model PSF summed to the LSF, convolved with the tube (METHOD §3 table). ISM modes scale PSFWidget's ISM widths by the LSF/PSF ratios. Measured / predicted ratios per metric; a note for processed data |
| T4.2 Bead link [THE-03] | **Done (synthetic database)** | `beadlink`: read-only snapshot of a PSFWidget database; same instrument, objective, preset, and modality; closest session within 30 days (`--bead-window`); bead-predicted width and ratios |
| T4.3 Spec limits [THE-04], profiles [THE-05] | **Done; figure in M4** | Width and ratio limits from the profile's `[spec]`, pass/fail per metric. The aligned, fitted, predicted, and bead-predicted lateral profiles go to `_profiles.csv`; the plot is part of the session report (M4). Improvement-factor limits come with pairs |
| T5.1 Pairing [CMP-01], registration [CMP-02] | **Done (synthetic)** | `compare.pairing`: pair rules (modality, enhancement, processing, pinhole), time and stage tolerances, automatic pairing of a list of images (`find_pairs`, for AUT-03). `compare.register`: resampling to the SR grid, lateral then 3D cross-correlation to 1/20 voxel, padded so large shifts do not wrap. **Not done:** stage positions are not read from files (not in PSFWidget's metadata; needs the reference files) |
| T5.2 Matching, statistics, bleaching [CMP-03 … CMP-05, CMP-07] | **Done (synthetic)** | `compare.matching`, `compare.statistics`, `compare.pair`; `mtwidget pair` with `--unpaired`. Improvement-factor spec limits. On SYN-PAIR: shift within 10 nm, paired factors within 2% of the truth (VV_PLAN asks for 3%), 30% signal loss found within 3% |
| T5.3 Cross-instrument comparison [CMP-06] | **Done (synthetic)** | `mtwidget compare`: per configuration and period, mean measured, predicted, and bead-predicted widths, and pair improvement factors; CSV. The comparison report comes with M4b |

Not yet checked: the predictions against real widths (VAL-04, needs T0.3),
the bead link against a real PSFWidget database of the facility, and
registration and matching on real confocal/SR pairs, where processing and
noise differ more than in SYN-PAIR. The bleaching check includes detector
gain differences between modalities (METHOD §4.1); how large they are in a
real pair is seen on the reference set.

## 6. M4 (database, tracking, reports, automation)

| Task | Status | Notes |
|---|---|---|
| T6.1 Results database [TRK-01, TRK-02, NFR-08, NFR-12] | **Done** | `tracking.schema`, `tracking.store`: append-only tables (triggers), audit log, configuration key with enhancement and processing, duplicate check by file hash; network shares refused |
| T6.2 Control charts, events, exclusions [TRK-03 … TRK-05] | **Done** | PSFWidget's `control_series`, Westgard rules, and charts on converted points; automatic slide events; signal-level warning; `mtwidget track` |
| T6.3 Export, backup, merge [TRK-06], audit [QA-06] | **Done** | Long CSV export; verified backup with SHA-256; idempotent import by UUID; audit log print and CSV |
| T6.4 Reports [REP-01 … REP-07] | **Done** | `report` package on PSFWidget's report blocks and renderers: field, pair, trend, comparison, and audit reports in HTML and PDF; XLSX workbooks; file-name templates; no overwriting; branding. PSFWidget's renderers sign the footer "by PSFWidget"; MicrotubuleWidget's name and version are prefixed (upstream request 3). Not yet reviewed by the facility (VAL-09) |
| T6.5 Automation [AUT-02, AUT-03], GLP [QA-02 … QA-05] | **Done** | `automation` package: TOML configuration, watch folders with pairing and orphans, per-pattern metadata overrides, trend and backup jobs on PSFWidget's schedules, status and alert files, lock, run log; `glp`: approve (revisions) and verify, `selftest` (IQ/OQ record). Each file is processed by the same code as `analyze` and `pair` |

## 7. M5 (napari GUI)

| Task | Status | Notes |
|---|---|---|
| T7.1 Microtubule analysis widget [UI-01, UI-05, SEG-11, SEG-12] | **Done** | `napari.session.FieldSession` (Qt-free) runs `mtwidget analyze`; the widget adds file, series, profile, raw file, metadata table with overrides, channel roles, settings, drawn exclusion regions, 3D segment paths coloured by status, segment table and detail figure, review, record, reports, approval. Work runs in worker threads |
| T7.2 Modality comparison widget [UI-02] | **Done** | `PairSession` runs `mtwidget pair`: suggested pair rule, unpaired option, registered overlay or side by side, matched segments, ratio plot, record, report |
| T7.3 Tracking widget [UI-03] | **Done** | `TrackingSession` and PSFWidget's chart: configurations and pairs with their Westgard state, hover and click, exclusions, events with new limits, chart export |
| T7.4 Profile editor [UI-04] | **Done** | TOML text with template, validation (with the instrument profile) before saving |
| T7.5 Sample data, reader [UI-06, IMP-10] | **Done** | Synthetic field under *File → Open Sample*; a dropped file opens in the analysis widget |
| T7.6 GUI tests | **Done** | pytest-qt on a virtual display in a separate CI job (`gui`), GUI coverage gate 85% (`tests/gui-coverage.toml`); now 89% |

Not yet done: the GUI script with the facility's users (VAL-08), Windows
GUI runs in CI (PSFWidget's job shows the runner's OpenGL problem), and
linked cameras between the two images of a pair (they are overlaid or placed
side by side in one view instead).

## 8. M6 (documentation, release, validation)

| Task | Status | Notes |
|---|---|---|
| T8.1 Manual, SOP, method [UN-10] | **Done (to be reviewed)** | Manual rewritten to the software as built; every command line and option in it is checked against the program, and the Python example is run, by the tests (`tests/test_manual.py`, `tests/test_api.py`). README updated |
| T8.2 API reference [UI-07] | **Done** | `microtubulewidget.api` (`analyze_file`, `analyze_pair`, the sessions, `ResultsStore`, …); UI-07's names revised (D-07). `tools/build_api_docs.py` (pdoc, fails on any warning) in CI; GitHub Pages workflow |
| T8.3 Packaging and release [NFR-13] | **Done** | Release workflow (build, twine, wheel installed from the validated pins with the self-test on three OSs, GitHub release); `requirements/validated-*.txt`; [release checklist](RELEASE_CHECKLIST.md); a CI job builds the packages and runs the self-test from the pins. **Not PyPI** until PSFWidget is released (git-URL pin) |
| T9.1 Validation protocols | **Drafted** | [VAL-01 … VAL-09](validation/protocols/README.md) and the [GUI test script](validation/GUI_TEST_SCRIPT.md), with `tools/manual_comparison.py` (VAL-01) and `tools/repeatability.py` (VAL-03). Need the facility's input (**TBD** items) and approval before execution |
| T9.2 Studies and V&V summary [QA-07] | Waiting | Reference images (T0.3), staff, and instruments |

## 9. Test summary

260 tests (6 of them GUI tests, which need the `gui-test` extra and a
display); the full suite takes about 6 minutes. Requirement-tagged tests
now also cover THE-01 … THE-05, CMP-01 … CMP-07, TRK-01 … TRK-06,
REP-01 … REP-07, AUT-01 … AUT-03, QA-01, QA-02, QA-05, UI-01 … UI-07, and NFR-03 (the VAL-01 tool).

## 10. Outstanding and waiting on whom

| Item | Waiting on |
|---|---|
| Reference images from the three instrument pairs (T0.3) | Facility |
| Answers to PLAN §8 (slide, objectives, SR processing, Live-SR software, limits) | Facility manager |
| Approval of PLAN, METHOD, VV_PLAN | Project lead + facility manager |
| Upstream PSFWidget requests (read-only database, now worked around with a snapshot; series dialog) | PSFWidget maintainers |
| Where CZI/ND2 files store SR processing parameters (T1.2), and whether raw and processed files match voxel for voxel (T1.3) | Reference files (T0.3) |

## 11. Next

M1–M6 are built. What remains needs the facility: approval of the plan and
the protocols, the reference images (T0.3), the validation studies (T9.2),
and the first release (v1.0.0, per the release checklist). When the reference files arrive: M1 golden fixtures per format,
vendor processing metadata, raw-link checks, and the first look at real data.
