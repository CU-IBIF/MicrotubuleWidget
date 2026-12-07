# MicrotubuleWidget

MicrotubuleWidget is a resolution check on a biological sample, built to
work alongside [PSFWidget](https://github.com/CU-IBIF/PSFWidget). From 3D
confocal and super-resolution stacks of a standard BPAE cell slide (DAPI,
Texas Red-X phalloidin, anti-tubulin with BODIPY FL) it will:

- segment microtubules in 3D and keep only single, isolated, in-focus,
  **unsaturated** microtubules with enough signal, giving a reason for every
  rejection;
- measure their **lateral and axial width** (FWHM) along each segment and
  report the field average with its confidence interval;
- compare **confocal and super-resolution** on the same field and the same
  microtubules (Zeiss LSM 980 / Airyscan, Nikon AX R / NSPARC, Yokogawa
  CSU-X1 / Live-SR) as an improvement factor, and compare instruments;
- compare widths with those **predicted** from the theoretical PSF and with
  the **bead PSF** measured by PSFWidget on the same configuration;
- track every metric on Levey-Jennings charts with Westgard rules and write
  session, pair, trend, and comparison reports (HTML, PDF, CSV, XLSX), with
  PSFWidget's database, scheduling, approval, and GLP records.

It will have a napari GUI, a command-line interface (`mtwidget`), and a
Python API, in the same style as PSFWidget, on which it builds.

> **Status:** planning (M0). This repository holds the plan for review; no
> code yet. See the documents below and the open questions in
> [PLAN §8](docs/PLAN.md#8-open-questions-for-stakeholders).

## Documentation

| Document | For |
|---|---|
| [Project plan](docs/PLAN.md) | Scope, stakeholders and user needs, requirements, architecture, tasks, milestones, decisions, open questions, risks |
| [V&V plan](docs/VV_PLAN.md) | How each requirement is verified and each user need validated |
| [Measurement method](docs/METHOD.md) | What a microtubule width measures, the labelled-microtubule model, predicted widths, pipeline, limits |
| [Traceability matrix](docs/traceability.csv) | Requirement → user needs → verification methods → activities |
| [User manual (draft)](docs/manual/USER_MANUAL.md) | The planned GUI, CLI, profiles, results, comparisons, tracking, reports, automation |
| [Acquisition SOP (draft)](docs/manual/ACQUISITION_SOP.md) | How to image the BPAE slide on each instrument pair |
| [Example profiles (draft)](examples/profiles/README.md) | Profiles for the three instrument pairs |

## License

MIT. See [LICENSE](LICENSE).
