# MicrotubuleWidget: Status and Outstanding Items

**Date:** 2026-12-08 · **Milestone:** M0 (foundation) done except reference data and plan approval; M2 (segmentation and widths) on synthetic data done
**Plan:** [PLAN.md](PLAN.md) §5–6 · **V&V:** [VV_PLAN.md](VV_PLAN.md)

## 1. M0 tasks

| Task | Status | Notes |
|---|---|---|
| T0.1 Scaffolding | **Done** | `pyproject.toml` (hatchling + hatch-vcs versions from git), src layout, ruff, mypy (strict), pre-commit, CI (lint, types, traceability, licences; tests on Windows, macOS, Linux × Python 3.12–3.14; a report-only job against PSFWidget `main`), requirement markers (`@pytest.mark.req`, `--req-report`), `tools/traceability.py` (now with the user-needs column), coverage gate 85% |
| T0.2 PSFWidget dependency | **Done** | Pinned to PSFWidget commit `44e36899` (no release yet); supported range checked at run time (`microtubulewidget.compat`, NFR-13); API inventory and upstream requests in [PSFWIDGET_API.md](PSFWIDGET_API.md). Clean install from the pin verified |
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
| T2.4 Manual review [SEG-12] | Not started | GUI, M5 |
| T3.1–T3.4 Cross-sections, fits, summaries [MET-01 … MET-07] | **Done** | Pixel-centre lateral profiles, axial fits, aligned-profile fit, length-weighted bootstrap summaries |
| T3.8 Accuracy study [NFR-01, NFR-02] | **Done (synthetic)** | [validation/width_accuracy.md](validation/width_accuracy.md): segment bias ≤ 0.5% for 98–392 nm lateral and 302–901 nm axial; 97.6% of valid segments accepted, 96.5% of defects rejected correctly (18 fields) |
| CLI `mtwidget analyze` [AUT-01 subset, REP-04] | **Done** | Reads files through PSFWidget, expected width from its theory, writes segment, station, field and centreline CSVs and a run record; exit codes as PSFWidget |

**M2 exit:** NFR-01 and NFR-02 met on synthetic data; CLI writes CSV. The
first look at real data waits for T0.3.

Known limitation: a crossing filament that merges into a segment's end as
a T is sometimes not seen (about 3% of crossing segments in the study).

## 4. Test summary

150 tests, 97.9% coverage (branch) of the package; the full suite takes
about 3 minutes. Requirement-tagged tests now cover SEG-01 … SEG-11,
SEG-13, SEG-14, MET-01 … MET-09, NFR-01, NFR-02, NFR-04, NFR-11, NFR-13,
REP-04 and AUT-01.

## 5. Outstanding and waiting on whom

| Item | Waiting on |
|---|---|
| Reference images from the three instrument pairs (T0.3) | Facility |
| Answers to PLAN §8 (slide, objectives, SR processing, Live-SR software, limits) | Facility manager |
| Approval of PLAN, METHOD, VV_PLAN | Project lead + facility manager |
| Upstream PSFWidget requests (read-only database; series dialog) | PSFWidget maintainers |
| Nucleus (DAPI) channel in synthetic fields, for SEG-11 tests | Developer, with M2 |

## 6. Next

M1 (import, channel roles, profiles) needs the reference files for its
golden fixtures; the profile schema can start now. Then M3 (theory and bead
link) on the M2 results.
