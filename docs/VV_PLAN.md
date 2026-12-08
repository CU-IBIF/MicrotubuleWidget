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
| GUI | Manual GUI test script (to be written in M5, like PSFWidget's) plus pytest-qt tests in a headless viewer | All steps pass; UI responsive (UI-05) |
| Coexistence | Install PSFWidget and MicrotubuleWidget in one napari environment on each OS | Both plugins load; both self-tests pass (NFR-13) |
| Performance | 2048 × 2048 × 40 two-channel field; pair | NFR-05 |

### 2.4 Level 4: Validation (with facility staff; M5–M6)

Each study follows a protocol approved before it starts and recorded with
the templates of PSFWidget (`docs/validation/templates/`).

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

`docs/traceability.csv` lists every requirement with its priority, the user
needs it serves, the verification methods (**U** unit, **I** integration,
**S** system, **V** validation, **R** review/inspection), and the
activities. As in PSFWidget, tests carry requirement markers
(`@pytest.mark.req("MET-01")`) and `tools/traceability.py --check` fails CI
when a Must requirement has no test or a test names an unknown ID. Each user
need is validated by at least one VAL activity:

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
