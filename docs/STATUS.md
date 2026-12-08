# MicrotubuleWidget: Status and Outstanding Items

**Date:** 2026-12-08 · **Milestone:** M0 (foundation), in progress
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

## 3. Test summary

83 tests, 98.6% line coverage of the package. Requirement-tagged tests so
far: MET-08 (tube model), NFR-01 and NFR-02 (generator ground truth for the
accuracy and selection studies), NFR-11 (licences), NFR-13 (PSFWidget
compatibility and API).

## 4. Outstanding and waiting on whom

| Item | Waiting on |
|---|---|
| Reference images from the three instrument pairs (T0.3) | Facility |
| Answers to PLAN §8 (slide, objectives, SR processing, Live-SR software, limits) | Facility manager |
| Approval of PLAN, METHOD, VV_PLAN | Project lead + facility manager |
| Upstream PSFWidget requests (read-only database; series dialog) | PSFWidget maintainers |
| Nucleus (DAPI) channel in synthetic fields, for SEG-11 tests | Developer, with M2 |

## 5. Next: M1 (import and profiles) and M2 (segmentation and widths)

M1 needs the reference files for its golden fixtures; the profile schema and
channel roles can start before. M2 can start now on synthetic data: ridge
filter, skeleton graph, selection filters, cross-section fits, and the
accuracy study (NFR-01, NFR-02).
