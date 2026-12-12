# Validation protocols (drafts)

Draft protocols for VAL-01 to VAL-09 (docs/VV_PLAN.md §2.4), prepared for
review (T9.1). Each must be completed (items marked **TBD**) and approved by
the facility manager **before** the study starts, then executed and recorded
with PSFWidget's templates ([templates](https://github.com/CU-IBIF/PSFWidget/tree/main/docs/validation/templates)), as VV_PLAN §2.4 says.
None has been executed: they need the reference images (T0.3) and the
facility's staff and instruments.

| Protocol | Study | Tool |
|---|---|---|
| [VAL-01](VAL-01.md) | Agreement with manual measurement | `tools/manual_comparison.py` |
| [VAL-02](VAL-02.md) | Selection review | napari analysis widget |
| [VAL-03](VAL-03.md) | Repeatability and reproducibility | `tools/repeatability.py` |
| [VAL-04](VAL-04.md) | Theory and improvement sanity | `mtwidget track export`, `compare` |
| [VAL-05](VAL-05.md) | Known-perturbation sensitivity | reports, `track status` |
| [VAL-06](VAL-06.md) | Consistency with beads | `--psf-db` |
| [VAL-07](VAL-07.md) | Parallel run | `mtwidget watch`, `report audit` |
| [VAL-08](VAL-08.md) | Usability | GUI, [GUI_TEST_SCRIPT.md](../GUI_TEST_SCRIPT.md) |
| [VAL-09](VAL-09.md) | Report fitness | `mtwidget approve`, `verify` |

The synthetic accuracy and selection study that precedes them is
[../width_accuracy.md](../width_accuracy.md) (NFR-01, NFR-02).
