# MicrotubuleWidget: Verification & Validation (V&V) Plan

**Status:** Draft v0.1, for review · **Date:** 2026-12-07
**Companion documents:** [Project Plan & Requirements](PLAN.md) · [Measurement method](METHOD.md) · [Traceability matrix](traceability.csv)

---

## 1. Purpose

This plan defines how MicrotubuleWidget will be shown to meet its
requirements (**verification**: did we build it right?) and to serve its
users (**validation**: did we build the right thing? Does a microtubule
width on the BPAE slide reliably show the resolution of each modality and
changes in it?). It follows the V-model and the conventions of
[PSFWidget's V&V plan](https://github.com/CU-IBIF/PSFWidget/blob/main/docs/VV_PLAN.md),
so that both tools can be validated and audited the same way under the GLP
requirements (PLAN §3.11).

```
 User needs (PLAN §2.2) ──────────────────────► Validation (VAL-01 … VAL-09)
   Requirements (PLAN §3) ──────────────────► System tests (CLI, GUI, watch folders, pairs)
     Architecture (PLAN §4) ───────────────► Integration tests (pipeline, DB, reports, PSFWidget link)
       Module design ─────────────────────► Unit tests (ridge filter, graph, fits, filters, stats)
```

---

## 2. V&V levels

### 2.1 Level 1: Unit verification (automated, every commit)

| Area | Approach | Pass criteria |
|---|---|---|
| Cross-section fits | Noiseless Gaussian and shell ⊗ Gaussian profiles, FWHM 2–12 px, sub-pixel offsets, sloped backgrounds; Monte Carlo with Poisson + read noise at peak SNR 5–100 (≥ 500 realisations per condition) | Noiseless: \|error\| < 0.1%. SNR ≥ 20 at Nyquist: station bias ≤ 1%; segment bias ≤ 2% (NFR-01). Tables generated into `docs/validation/width_accuracy.md` |
| Sampling along curved centrelines | Synthetic arcs (radius 2–20 µm) and sinusoids | Width bias ≤ 1% for curvature radius ≥ 2 µm |
| Ridge filter and mask | Synthetic lines at known positions, orientations (all 3D directions), widths | Recall ≥ 99% of line length at SNR ≥ 10; centreline error ≤ 0.2 px |
| Skeleton graph | Hand-built skeletons: crossings, T- and Y-junctions, loops, isolated voxels | Exact junction and segment counts |
| Selection filters | One test per rejection reason with constructed cases at, just below, and just above each threshold | 100% correct accept/reject and reason |
| Saturation level | Integer and float data, stated and unstated bit depths, clipping plateaus, raw-file linkage | Level as specified (PLAN SEG-07) |
| Labelled-tube model | Projected profile vs numerical integration of the shell; quadrature correction vs model fit | Within 0.5 nm |
| Predicted widths | LSF ⊗ shell from PSFWidget models vs independent numerical projection of the 3D model PSF | Within 1% |
| Statistics | Bootstrap CI coverage on simulated distributions; weighted means; Wilcoxon against `scipy.stats` | CI coverage 93–97% for nominal 95%; exact agreement with reference |
| Registration | Known 3D shifts (sub-pixel) and scale between synthetic image pairs | Shift error ≤ 0.1 px; scale applied exactly |
| Segment matching | Pairs with known correspondences, including missing and split segments | Precision and recall = 100% on constructed cases |
| Profiles and processing metadata | Schema validation, reference to PSFWidget profile, precedence file < profile < user | All cases pass with clear errors |

### 2.2 Level 2: Integration verification (automated, every PR)

| Area | Approach | Pass criteria |
|---|---|---|
| Synthetic field pipeline | SYN-MT fields (§3) through load → … → report | All stages succeed; DB rows equal in-memory results; report has all required sections |
| Accuracy on fields | SYN-MT at true widths 100–400 nm lateral, 300–900 nm axial, SNR 10–100 | NFR-01 |
| Selection on fields | SYN-DEF fields with injected defects | NFR-02 |
| Golden real files | ≥ 1 processed and raw file per instrument pair (GOLD-MT): channels, roles, processing metadata, voxel sizes | Exact match to JSON fixtures |
| Pair pipeline | SYN-PAIR (same filaments, two PSFs, known shift) and GOLD-MT pairs | Known improvement factor recovered within 3% (synthetic); pair runs end to end (real) |
| PSFWidget link | A PSFWidget database fixture built by PSFWidget itself | Correct session found by configuration and date window; read-only (no write possible; file hash unchanged) |
| Database | Append-only enforcement on every history table; audit entries; backup and import round trip | No UPDATE/DELETE accepted; round trip identical |
| Reports | Session, pair, trend, comparison reports in HTML and PDF from fixtures | Required sections present; PDF valid |
| Reproducibility | Same file twice | Bit-identical (NFR-04) |
| PSFWidget compatibility | CI job against the pinned PSFWidget and the latest PSFWidget `main` | Pinned: pass (gate). Latest: report only, to give warning of upstream changes |

### 2.3 Level 3: System verification (per release)

| Area | Approach | Pass criteria |
|---|---|---|
| CLI | Scripted scenarios for every command | Exit codes, outputs, logs as specified |
| Watch folder with pairing | Drop confocal and SR files in either order, with delays, an orphan, a duplicate, and a corrupt file | Each pair analysed once; orphan analysed alone after the timeout; corrupt file logged without stopping the run (NFR-07, AUT-03) |
| Soak test | 7 days of the built-in scheduler on Windows and Linux | No missed runs; memory growth < 10% |
| Alerts | Inject a field breaking a 1₃ₛ rule | `ALERT.txt` and FAIL in the report |
| GUI | Manual [GUI test script](validation/GUI_TEST_SCRIPT.md) part A on Windows and macOS, plus pytest-qt tests in a headless viewer (CI `gui` job) | All steps pass; UI responsive (UI-05) |
| Coexistence | Install PSFWidget and MicrotubuleWidget in one napari environment on each OS | Both plugins load; both self-tests pass (NFR-13) |
| Performance | 2048 × 2048 × 40 two-channel field; pair | NFR-05 |

### 2.4 Level 4: Validation (with facility staff; M5–M6)

Each study follows a protocol approved before it starts and recorded with
the templates of PSFWidget ([`docs/validation/templates/`](https://github.com/CU-IBIF/PSFWidget/tree/main/docs/validation/templates)); the drafts are in [validation/protocols/](validation/protocols/README.md).

| ID | Activity | Method | Acceptance criteria |
|---|---|---|---|
| VAL-01 | **Agreement with manual measurement** | ≥ 30 fields across the three instrument pairs (confocal and SR). An expert measures ≥ 20 isolated microtubules per field in Fiji (line profile across, Gaussian fit), blind to the tool's result; the tool's field mean on the same microtubules and on its own selection. Bland–Altman | Mean bias ≤ 5%; 95% limits of agreement within ±10% or the inter-segment SD (NFR-03). The tool's own selection gives a field mean within 5% of the expert's |
| VAL-02 | **Selection review** | Two reviewers classify 300 tool-accepted and 300 tool-rejected segments (single / bundle / crossing / saturated / out of focus) blind to the tool's decision | ≥ 95% of accepted segments judged single, isolated, in focus, unsaturated; rejection reasons agree with reviewers in ≥ 90% |
| VAL-03 | **Repeatability and reproducibility** | Same fields re-imaged 10× in one day; 3 operators over 5 days (new fields each time) on each instrument pair | CV of field mean width ≤ 4% lateral, ≤ 6% axial (repeatability); ≤ 6% and ≤ 8% (reproducibility). Sets Levey-Jennings limits |
| VAL-04 | **Theory and improvement sanity** | All pairs from VAL-03 | Measured/predicted lateral ratio 1.0–1.3 for confocal; lateral improvement factor 1.2–2.0 for every SR mode with CI excluding 1.0; values outside are investigated (metadata, processing, alignment) |
| VAL-05 | **Known-perturbation sensitivity** | Deliberate changes: confocal pinhole 1 → 3 AU; SR processing off vs on; correction collar off by 0.02 mm (or wrong immersion); 2× undersampling; deliberately saturated acquisition; Airyscan with a misaligned detector if the service engineer can provide it | Each change moves the expected metric in the expected direction beyond the VAL-03 noise, and is flagged (spec, Westgard, sampling, or saturation warning) |
| VAL-06 | **Consistency with beads** | On each configuration, PSFWidget bead session and MicrotubuleWidget session on the same day | Measured MT width / bead-predicted width within 0.95–1.20 laterally; deviations explained (labelling, mountant, depth) |
| VAL-07 | **Parallel run** | ≥ 4 weeks of scheduled sessions on the three instrument pairs alongside PSFWidget bead QC | Every instrument problem found by bead QC that affects resolution is also visible in the microtubule metrics, or the difference is explained; ≤ 1 unexplained Westgard rejection per configuration per month |
| VAL-08 | **Usability** | 3–5 users (manager, researcher, engineer) on scripted tasks; think-aloud; SUS | Task completion ≥ 90%; session ≤ 10 min, pair ≤ 15 min (NFR-09); SUS ≥ 70 |
| VAL-09 | **Report fitness** | Facility manager and one external reader review session, pair, trend, and comparison reports | Understandable without the tool; status, comparison, and provenance clear; sign-off recorded |

### 2.5 Inherited verification (PSFWidget)

Requirements met by PSFWidget code (marked *[PSF …]* in the plan) inherit
PSFWidget's unit and integration verification for the pinned version. Here
only their **integration** is verified (that MicrotubuleWidget calls them
correctly and records the result), plus the compatibility job (§2.2). A
change of the pinned PSFWidget version is a change under §8 and requires the
integration suite, the self-test, and a review of PSFWidget's changelog for
changes to theory, readers, or Westgard rules.

---

## 3. Test data

| Dataset | Content | Source | Storage |
|---|---|---|---|
| **SYN-MT** | Synthetic fields: worm-like-chain filaments in a 1–3 µm layer above the coverslip; labelled shell; Gaussian or PSFWidget theoretical PSF; background haze; Poisson and read noise; grid of widths, SNR, sampling | Generator (T0.4), seeded | Generated in CI |
| **SYN-DEF** | Defects: crossings, 2–3 microtubule bundles (spacing 0–40 nm), saturated segments, tilted segments, z-edge segments, nucleus overlap | Generator | Generated in CI |
| **SYN-PAIR** | The same filaments rendered with confocal and SR PSFs, shifted and resampled | Generator | Generated in CI |
| **GOLD-MT** | Small real crops: each instrument pair, processed and raw, each format | Facility (T0.3) | Not in git; `tests/data/manifest.json` with SHA-256; metadata inspected for personal data before any publication |
| **REF-MT** | Full fields for VAL-01 … VAL-06 | Facility, per the acquisition SOP | External storage with manifest |
| **PERT-MT** | Perturbed acquisitions for VAL-05 | Facility | External storage with manifest |
| **LJ-SIM** | Simulated longitudinal series with shifts, drifts, slide changes, fading | Generated (as PSFWidget's demo) | Generated in CI |

---

## 4. Traceability

### 4.1 Requirements

Legend: **U** = Unit, **I** = Integration, **S** = System, **V** = Validation, **R** = Review or inspection.

| Requirement | Verification method | Test / activity reference |
|---|---|---|
| IMP-01 | I, S | GOLD-MT reader fixtures (all formats); cross-platform install |
| IMP-02 | I, S | GOLD-MT multi-series fixtures; GUI series dialog test |
| IMP-03 | U, I | Channel-role tests; GOLD-MT channel fixtures |
| IMP-04 | I | GOLD-MT metadata fixtures (inherited PSFWidget readers) |
| IMP-05 | U, I | Processing-metadata tests; GOLD-MT processed/raw fixtures; warning on unknown processing |
| IMP-06 | U, I | Resolver precedence and missing-parameter tests |
| IMP-07 | U, I | Raw-link saturation tests; report statement without raw |
| IMP-08 | U | Hash tests for processed and raw inputs |
| IMP-09 | U, I | Profile schema validation; reference to PSFWidget profile; hashes recorded |
| IMP-10 | I, S | Reader claims each extension; drag and drop (GUI script) |
| IMP-11 | I, S | Tiled analysis equals whole-image analysis on SYN-MT; memory cap test |
| IMP-12 | U, I | Per-format parsing tests, ambiguous and missing values left blank; database, report, and export round trip; database written before the values were stored; GOLD-MT metadata fixtures |
| SEG-01 | U, I | Ridge filter and threshold tests; SYN-MT recall |
| SEG-02 | U | Skeleton graph tests; centreline error on synthetic lines |
| SEG-03 | U, I, V | Filter threshold tests; SYN-DEF (NFR-02); VAL-02 |
| SEG-04 | U, I, V | Filter threshold tests; SYN-DEF (NFR-02); VAL-02 |
| SEG-05 | U, I, V | Filter threshold tests; SYN-DEF (NFR-02); VAL-02 |
| SEG-06 | U, I, V | Filter threshold tests; SYN-DEF (NFR-02); VAL-02 |
| SEG-07 | U, I, V | Filter threshold tests; SYN-DEF (NFR-02); VAL-02 |
| SEG-08 | U, I, V | Filter threshold tests; SYN-DEF (NFR-02); VAL-02 |
| SEG-09 | U, I, V | Filter threshold tests; SYN-DEF (NFR-02); VAL-02 |
| SEG-10 | U, I, V | Filter threshold tests; SYN-DEF (NFR-02); VAL-02 |
| SEG-11 | U, I, V | Filter threshold tests; SYN-DEF (NFR-02); VAL-02 |
| SEG-12 | I, S | Review tests (Qt-free session); GUI script |
| SEG-13 | U, I | Counts by reason equal SYN-DEF ground truth |
| SEG-14 | U, I | Minimum count/length tests; NOT EVALUATED status |
| SEG-15 | U, I | Detector tests on SYN-DEF (dim filaments found); preview and comparison tests; GUI test |
| SEG-16 | U, I | Drawn segments measured, marked, and warned of; GUI test |
| SEG-17 | U, I | Settings file round trip; CLI and GUI load tests |
| MET-01 | U, V | Fit Monte Carlo; SYN-MT accuracy (NFR-01); VAL-01 |
| MET-02 | U, V | Fit Monte Carlo; SYN-MT axial accuracy; VAL-01 |
| MET-03 | U | 2D cross-section fit tests |
| MET-04 | U | Aligned average profile and SE tests |
| MET-05 | U, I | Summary statistics and bootstrap CI coverage tests |
| MET-06 | U | Fit quality and station exclusion tests |
| MET-07 | U | Signal metric tests on known background and amplitude |
| MET-08 | U | Shell projection and correction tests |
| MET-09 | U | Nyquist warning tests |
| MET-10 | U, V | SYN-MT with field-dependent width; VAL-05 |
| MET-11 | U, V | Decorrelation on synthetic images of known resolution; VAL-04 |
| MET-12 | U | Synthetic parallel pairs at known spacings |
| MET-13 | U, V | Synthetic over-processed profiles; VAL-05 processing on/off |
| CMP-01 | U, S | Pairing rule tests; watch-folder pairing scenario |
| CMP-02 | U | Registration with known 3D shifts and scale |
| CMP-03 | U, I | Segment matching tests; SYN-PAIR |
| CMP-04 | U, I, V | Paired statistics tests; SYN-PAIR known factor; VAL-04 |
| CMP-05 | U | Unpaired comparison tests |
| CMP-06 | I, V | Comparison report from fixture DB; VAL-09 |
| CMP-07 | U | Bleaching check tests |
| THE-01 | U, R, V | Predicted width vs independent projection; citation review; VAL-04 |
| THE-02 | U, I | Ratio tests; processed-data statement in report |
| THE-03 | I, V | PSFWidget DB fixture: lookup, read-only; VAL-06 |
| THE-04 | U, S | Spec evaluation tests; alert scenario |
| THE-05 | I, R | Report figure snapshot; visual review |
| TRK-01 | I | DB persistence round trip |
| TRK-02 | I | Configuration keying tests incl. processing preset and pairs |
| TRK-03 | I, V | Integration with PSFWidget control/Westgard; LJ-SIM; VAL-07 |
| TRK-04 | U, I | Slide change creates event |
| TRK-05 | U, V | Signal covariate warning; LJ-SIM fading; VAL-07 |
| TRK-06 | I, S | Backup, export, import round trip; restore drill |
| REP-01 | I, R, V | Report generation tests; VAL-09 |
| REP-02 | I, R, V | Report generation tests; VAL-09 |
| REP-03 | I, R, V | Report generation tests; VAL-09 |
| REP-04 | I, R, V | Report generation tests; VAL-09 |
| REP-05 | U, I | Path template and no-overwrite tests |
| REP-06 | I, R, V | Report generation tests; VAL-09 |
| REP-07 | I, R | Branding test; visual review |
| AUT-01 | S | CLI scenarios for every command |
| AUT-02 | S | Watch-folder and scheduler scenarios; 7-day soak; alert test |
| AUT-03 | S | Pairing in watch folder: order, delay, orphan, duplicate |
| UI-01 | S, V | pytest-qt tests; GUI script; VAL-08 |
| UI-02 | S, V | pytest-qt tests; GUI script; VAL-08 |
| UI-03 | S | pytest-qt tests; GUI script |
| UI-04 | S | pytest-qt tests; GUI script |
| UI-05 | S | Worker-thread tests; GUI script |
| UI-06 | I | Sample data opens through npe2 |
| UI-07 | R, I | Every public name documented; API usage tests |
| NFR-01 | U, I | SYN-MT Monte Carlo; width_accuracy.md |
| NFR-02 | I | SYN-DEF selection study |
| NFR-03 | V | VAL-01 |
| NFR-04 | I | Reproducibility test |
| NFR-05 | S | Benchmark |
| NFR-06 | S | CI matrix; manual install |
| NFR-07 | S | Corrupt-file and empty-field scenarios |
| NFR-08 | I, R | Append-only trigger tests; schema review |
| NFR-09 | V | VAL-08 |
| NFR-10 | R | Coverage gate ≥ 85%; docs review |
| NFR-11 | R | Licence audit; CI licence check |
| NFR-12 | R, S | Network-share refusal test; priority test |
| NFR-13 | I, S | Pinned and latest PSFWidget CI jobs; coexistence install; self-test version check |
| QA-01 | I, R | Identity and UTC on every record type |
| QA-02 | I, S, V | Approval round trip; re-issue versioning; VAL-09 |
| QA-03 | I | Profile, PSF profile, and config hashes recorded; change detected |
| QA-04 | I | Hash linkage; no-overwrite; backup verification |
| QA-05 | S, R | Self-test on clean install per OS; IQ/OQ record review |
| QA-06 | I | Audit export and review report for a period |
| QA-07 | R | Validation document set reviewed at release |

`docs/traceability.csv` is generated from this table and PLAN §3 by
`tools/traceability.py`: it lists every requirement with its priority, the
user needs it serves, the verification methods, and the activities.
`python tools/traceability.py --check` (CI and pre-commit) fails when the CSV
is stale or when a requirement lacks a row here. As in PSFWidget, tests carry
requirement markers (`@pytest.mark.req("MET-01")`); an unknown ID fails test
collection, and `pytest --req-report=FILE` writes the coverage-by-requirement
report kept with each release.

### 4.2 User needs

Each user need is validated by at least one VAL activity:

| Need | Validated by |
|---|---|
| UN-01 | VAL-01, VAL-04 |
| UN-02 | VAL-04, VAL-05 |
| UN-03 | VAL-04, VAL-09 |
| UN-04 | VAL-02 |
| UN-05 | VAL-03, VAL-07 |
| UN-06 | VAL-08 |
| UN-07 | VAL-06 |
| UN-08 | VAL-09 |
| UN-09 | System soak test; VAL-07 |
| UN-10 | VAL-03 (operators follow the SOP) |
| UN-11 | Records review at release (QA-07) |

---

## 5. V&V by milestone

| Milestone | Activities | Gate |
|---|---|---|
| M0 | Requirements review; generator self-tests; CI live | Plan and requirements approved |
| M1 | GOLD-MT import fixtures; profile tests | IMP Musts verified |
| M2 | Fit Monte Carlo; filter tests; SYN-MT and SYN-DEF fields | NFR-01, NFR-02; SEG and MET Musts verified |
| M3 | Predicted widths; SYN-PAIR; PSFWidget link | THE and CMP Musts verified |
| M4 | DB, report, CLI, watch-folder pairing; 7-day soak | TRK, REP, AUT Musts verified |
| M5 | GUI script; VAL-02, VAL-03, VAL-08 | Beta accepted by facility manager |
| M6 | VAL-01, VAL-04 … VAL-07, VAL-09; traceability report; summary report | All Musts verified and validated; no open Critical/Major anomalies |

---

## 6. Anomaly management

As PSFWidget: every failed test or finding is a GitHub issue labelled
`anomaly` with severity **Critical** (wrong widths, data loss, silent
failure), **Major** (requirement not met, workaround exists), or **Minor**.
No release with open Critical or Major anomalies without a signed risk
acceptance by the facility manager. Each fix links a regression test.
Anomalies found in PSFWidget code are reported upstream and linked.

---

## 7. Records

| Record | When | Owner |
|---|---|---|
| Approved PLAN.md, METHOD.md, VV_PLAN.md | M0 | Project lead + facility manager |
| Traceability matrix and generated coverage-by-requirement report | Continuous; frozen per release | Developer |
| Width accuracy report (`docs/validation/width_accuracy.md`) | M2, each release | Developer |
| Validation protocols VAL-01 … VAL-09 (before execution) | M4 | Project lead |
| Validation records with data manifests | M5–M6 | Project lead + facility staff |
| IQ/OQ records (`mtwidget selftest`) per installation | Each installation | Administrator |
| V&V summary report and release sign-off | M6 / each release | Facility manager |

---

## 8. Change control

- Requirement changes go through a PR updating PLAN.md and the traceability
  matrix together.
- Changes to the computation of any **tracked metric** (ridge filter, selection
  thresholds, fit model, summary statistic, shell model) and changes of the
  pinned PSFWidget version that affect theory or readers are versioned and
  require either re-analysis of historical data or an automatic event on the
  affected Levey-Jennings charts recommending a re-baseline.
- Every release has a semantic version, stored with every result together
  with the PSFWidget version.
