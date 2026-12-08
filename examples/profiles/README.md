# Example microtubule profiles (drafts)

These profiles follow the microtubule profile format (PLAN IMP-09, user
manual §5; loader `microtubulewidget.profiles`) for the three instrument
pairs; `tests/test_profiles.py` checks that they are valid. They are still
drafts: values marked `TBD` wait on the open questions in
[PLAN §8](../../docs/PLAN.md#8-open-questions-for-stakeholders).

Each profile refers to a PSFWidget instrument profile (`psf_profile`), which
supplies the instrument, objectives, channel matching, and optics. The paths
assume PSFWidget is checked out next to this repository; point them at your
facility's own PSFWidget profiles.

| File | Pair | PSFWidget profile |
|---|---|---|
| [lsm980-airyscan.toml](lsm980-airyscan.toml) | Zeiss LSM 980 confocal / Airyscan | `lsm980.toml` |
| [axr-nsparc.toml](axr-nsparc.toml) | Nikon AX R confocal / NSPARC | `axr-nsparc.toml` |
| [csu-livesr.toml](csu-livesr.toml) | Yokogawa CSU-X1 spinning disk / Live-SR | `csu-livesr.toml` |
