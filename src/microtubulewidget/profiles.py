"""Microtubule profiles (IMP-09, PLAN D-03).

A microtubule profile is a TOML file that refers to a PSFWidget instrument
profile, which supplies the instrument, objectives, channel matching, and
optics, and adds what is specific to the cell sample: the slide, the
labelled-microtubule model, channel roles, processing states, modality pairs,
analysis settings, specification limits, and tracking settings. The format is
described in the user manual, §5; ``examples/profiles/`` has one profile per
instrument pair.

Unknown sections and keys are errors, as in PSFWidget, so a misspelt key is
never ignored silently.
"""

from __future__ import annotations

import hashlib
import math
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any

from microtubulewidget.settings import AnalysisSettings
from microtubulewidget.theory import TubeModel

if TYPE_CHECKING:
    from psfwidget.profiles import InstrumentProfile

ROLES = ("tubulin", "nucleus", "actin")
"""Channel roles a profile may assign (IMP-03)."""

SPEC_KEYS = (
    "lateral_width_nm_max",
    "axial_width_nm_max",
    "improvement_lateral_min",
    "improvement_axial_min",
    "ratio_lateral_max",
    "ratio_axial_max",
)
"""Specification limits a facility may set (THE-04); none are shipped."""

PROCESSING_MATCH_KEYS = ("enhancement", "modality")
PAIR_SIDE_KEYS = ("modality", "enhancement", "processing", "pinhole_airy")
NONE_ENHANCEMENT = "none"
"""``match.enhancement`` value for images without resolution enhancement."""


class MicrotubuleProfileError(ValueError):
    """A microtubule profile is missing, malformed, or inconsistent."""


@dataclass(frozen=True)
class Sample:
    """The slide and the labelled-microtubule model."""

    product: str | None = None
    lot: str | None = None
    slide_id: str | None = None
    mountant_ri: float | None = None
    tube_inner_nm: float = TubeModel.inner_nm
    tube_outer_nm: float = TubeModel.outer_nm

    @property
    def tube(self) -> TubeModel:
        """The labelled-microtubule model of the sample."""
        return TubeModel(self.tube_inner_nm, self.tube_outer_nm)


@dataclass(frozen=True)
class Role:
    """How to find the channel of one role.

    Any of ``channel`` (a PSFWidget channel preset id), ``index``, or ``name``
    identifies it; ``emission_nm`` is the emission of the cell dye, which
    replaces the bead dye's emission from the instrument profile.
    """

    channel: str | None = None
    index: int | None = None
    name: str | None = None
    emission_nm: float | None = None


@dataclass(frozen=True)
class ProcessingRule:
    """A processing state, and the images it applies to (IMP-05).

    ``match`` keys: ``enhancement`` (the resolution enhancement in the
    metadata, or ``"none"``) and ``modality``.
    """

    id: str
    match: Mapping[str, str] = field(default_factory=dict)
    description: str = ""
    raw_required: bool = False
    """Processing changes intensities, so saturation is judged on the raw file (IMP-07)."""

    def matches(self, enhancement: str | None, modality: str | None) -> bool:
        """Whether this rule applies to an image with these metadata values."""
        wanted = self.match.get("enhancement")
        if wanted is not None:
            if wanted.lower() == NONE_ENHANCEMENT:
                if enhancement:
                    return False
            elif enhancement is None or enhancement.lower() != wanted.lower():
                return False
        wanted = self.match.get("modality")
        return wanted is None or (modality is not None and modality.lower() == wanted.lower())


@dataclass(frozen=True)
class PairRule:
    """A reference / enhanced modality pair to compare (CMP)."""

    id: str
    reference: Mapping[str, Any]
    enhanced: Mapping[str, Any]
    max_stage_distance_um: float = 5.0
    max_time_min: float = 15.0


@dataclass(frozen=True)
class MicrotubuleProfile:
    """A loaded microtubule profile with its PSFWidget instrument profile."""

    id: str
    instrument: InstrumentProfile
    psf_profile_path: Path
    sample: Sample = field(default_factory=Sample)
    roles: Mapping[str, Role] = field(default_factory=dict)
    processing: tuple[ProcessingRule, ...] = ()
    pairs: tuple[PairRule, ...] = ()
    settings: AnalysisSettings = field(default_factory=AnalysisSettings)
    exclude_nucleus: bool = False
    nucleus_margin_um: float = 1.0
    spec: Mapping[str, float] = field(default_factory=dict)
    baseline_sessions: int = 20
    tracking_metrics: tuple[str, ...] = ()
    """Metrics shown by ``track status``; empty for the default set."""
    tracking_rules: tuple[str, ...] = ()
    """Westgard rules; empty for all of PSFWidget's rules."""
    signal_warning_fraction: float = 0.5
    """Signal level below this fraction of its baseline warns of slide fading (TRK-05)."""
    sha256: str | None = None

    def processing_rule(self, rule_id: str) -> ProcessingRule:
        """Return the processing rule with this id."""
        for rule in self.processing:
            if rule.id == rule_id:
                return rule
        known = ", ".join(r.id for r in self.processing) or "none"
        raise MicrotubuleProfileError(f"no processing {rule_id!r} in profile (known: {known})")

    def match_processing(
        self, enhancement: str | None, modality: str | None
    ) -> ProcessingRule | None:
        """Return the first processing rule that matches, or ``None``."""
        return next((r for r in self.processing if r.matches(enhancement, modality)), None)


# ---------------------------------------------------------------- parsing


def _table(data: Mapping[str, Any], key: str, where: str) -> dict[str, Any]:
    value = data.get(key, {})
    if not isinstance(value, dict):
        raise MicrotubuleProfileError(f"{where}: [{key}] must be a table")
    return value


def _check_keys(data: Mapping[str, Any], allowed: tuple[str, ...] | set[str], where: str) -> None:
    unknown = sorted(set(data) - set(allowed))
    if unknown:
        raise MicrotubuleProfileError(
            f"{where}: unknown key(s) {', '.join(unknown)} (allowed: {', '.join(sorted(allowed))})"
        )


def _number(value: Any, where: str, *, positive: bool = True) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise MicrotubuleProfileError(f"{where} must be a number, got {value!r}")
    number = float(value)
    if not math.isfinite(number) or (positive and number <= 0):
        raise MicrotubuleProfileError(f"{where} must be a positive number, got {value!r}")
    return number


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise MicrotubuleProfileError(f"{where} must be a non-empty string, got {value!r}")
    return value


def _sample(data: dict[str, Any], where: str) -> Sample:
    _check_keys(data, {f.name for f in fields(Sample)}, f"{where} [sample]")
    values: dict[str, Any] = {}
    for key, value in data.items():
        if key in ("product", "lot", "slide_id"):
            values[key] = _text(value, f"{where} sample.{key}")
        else:
            values[key] = _number(value, f"{where} sample.{key}", positive=key != "tube_inner_nm")
    sample = Sample(**values)
    try:
        sample.tube  # noqa: B018 - validates the radii
    except ValueError as exc:
        raise MicrotubuleProfileError(f"{where} [sample]: {exc}") from exc
    if sample.mountant_ri is not None and not 1.0 <= sample.mountant_ri <= 2.0:
        raise MicrotubuleProfileError(f"{where} sample.mountant_ri must lie in 1–2")
    return sample


def _roles(data: dict[str, Any], where: str, instrument: InstrumentProfile) -> dict[str, Role]:
    _check_keys(data, ROLES, f"{where} [roles]")
    presets = {c.id for c in instrument.channels}
    roles: dict[str, Role] = {}
    for role, spec in data.items():
        here = f"{where} roles.{role}"
        if not isinstance(spec, dict):
            raise MicrotubuleProfileError(f"{here} must be a table")
        _check_keys(spec, {f.name for f in fields(Role)}, here)
        if not {"channel", "index", "name"} & set(spec):
            raise MicrotubuleProfileError(f"{here} needs channel, index, or name")
        channel = spec.get("channel")
        if channel is not None and _text(channel, f"{here}.channel") not in presets:
            raise MicrotubuleProfileError(
                f"{here}.channel {channel!r} is not a channel of instrument profile "
                f"{instrument.instrument_id!r} (has: {', '.join(sorted(presets)) or 'none'})"
            )
        index = spec.get("index")
        if index is not None and (
            isinstance(index, bool) or not isinstance(index, int) or index < 0
        ):
            raise MicrotubuleProfileError(f"{here}.index must be a non-negative integer")
        name = spec.get("name")
        roles[role] = Role(
            channel=channel,
            index=index,
            name=None if name is None else _text(name, f"{here}.name"),
            emission_nm=(
                None
                if spec.get("emission_nm") is None
                else _number(spec["emission_nm"], f"{here}.emission_nm")
            ),
        )
    return roles


def _processing(items: Any, where: str) -> tuple[ProcessingRule, ...]:
    if not isinstance(items, list):
        raise MicrotubuleProfileError(f"{where}: [[processing]] must be an array of tables")
    rules: list[ProcessingRule] = []
    for n, item in enumerate(items, start=1):
        here = f"{where} processing #{n}"
        if not isinstance(item, dict):
            raise MicrotubuleProfileError(f"{here} must be a table")
        _check_keys(item, ("id", "match", "description", "raw_required"), here)
        rule_id = _text(item.get("id"), f"{here}.id")
        match = item.get("match", {})
        if not isinstance(match, dict):
            raise MicrotubuleProfileError(f"{here}.match must be a table")
        _check_keys(match, PROCESSING_MATCH_KEYS, f"{here}.match")
        raw_required = item.get("raw_required", False)
        if not isinstance(raw_required, bool):
            raise MicrotubuleProfileError(f"{here}.raw_required must be true or false")
        rules.append(
            ProcessingRule(
                id=rule_id,
                match={k: _text(v, f"{here}.match.{k}") for k, v in match.items()},
                description=str(item.get("description", "")),
                raw_required=raw_required,
            )
        )
    ids = [r.id for r in rules]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        raise MicrotubuleProfileError(f"{where}: duplicate processing id(s) {duplicates}")
    return tuple(rules)


def _pairs(items: Any, where: str, processing: tuple[ProcessingRule, ...]) -> tuple[PairRule, ...]:
    if not isinstance(items, list):
        raise MicrotubuleProfileError(f"{where}: [[pair]] must be an array of tables")
    known = {r.id for r in processing}
    pairs: list[PairRule] = []
    for n, item in enumerate(items, start=1):
        here = f"{where} pair #{n}"
        if not isinstance(item, dict):
            raise MicrotubuleProfileError(f"{here} must be a table")
        _check_keys(
            item, ("id", "reference", "enhanced", "max_stage_distance_um", "max_time_min"), here
        )
        sides: dict[str, dict[str, Any]] = {}
        for side in ("reference", "enhanced"):
            value = item.get(side)
            if not isinstance(value, dict) or not value:
                raise MicrotubuleProfileError(f"{here}.{side} must be a non-empty table")
            _check_keys(value, PAIR_SIDE_KEYS, f"{here}.{side}")
            if "processing" in value and value["processing"] not in known:
                raise MicrotubuleProfileError(
                    f"{here}.{side}.processing {value['processing']!r} is not a processing id"
                )
            sides[side] = dict(value)
        extra = {
            k: _number(item[k], f"{here}.{k}")
            for k in ("max_stage_distance_um", "max_time_min")
            if k in item
        }
        pairs.append(
            PairRule(
                id=_text(item.get("id"), f"{here}.id"),
                reference=sides["reference"],
                enhanced=sides["enhanced"],
                **extra,
            )
        )
    return tuple(pairs)


_ANALYSIS_EXTRA = ("exclude_nucleus", "nucleus_margin_um")


def _analysis(data: dict[str, Any], where: str) -> tuple[AnalysisSettings, bool, float]:
    exclude = data.pop("exclude_nucleus", False)
    if not isinstance(exclude, bool):
        raise MicrotubuleProfileError(f"{where} analysis.exclude_nucleus must be true or false")
    margin = data.pop("nucleus_margin_um", 1.0)
    margin = _number(margin, f"{where} analysis.nucleus_margin_um", positive=False)
    if margin < 0:
        raise MicrotubuleProfileError(f"{where} analysis.nucleus_margin_um must not be negative")
    try:
        settings = AnalysisSettings.from_dict(data)
    except (TypeError, ValueError) as exc:
        raise MicrotubuleProfileError(f"{where} [analysis]: {exc}") from exc
    return settings, exclude, margin


def parse_profile(
    data: Mapping[str, Any], base_dir: Path, where: str = "profile", *, sha256: str | None = None
) -> MicrotubuleProfile:
    """Build a profile from parsed TOML; ``psf_profile`` is relative to ``base_dir``.

    Raises
    ------
    MicrotubuleProfileError
        If the profile is invalid or its instrument profile cannot be loaded.
    """
    from psfwidget.profiles import ProfileError, load_profile

    _check_keys(
        data,
        ("profile", "sample", "roles", "processing", "pair", "analysis", "spec", "tracking"),
        where,
    )
    head = _table(data, "profile", where)
    _check_keys(head, ("id", "psf_profile"), f"{where} [profile]")
    profile_id = _text(head.get("id"), f"{where} profile.id")
    psf_path = Path(_text(head.get("psf_profile"), f"{where} profile.psf_profile"))
    if not psf_path.is_absolute():
        psf_path = (base_dir / psf_path).resolve()
    try:
        instrument = load_profile(psf_path)
    except FileNotFoundError as exc:
        raise MicrotubuleProfileError(
            f"{where}: PSFWidget instrument profile not found: {psf_path}"
        ) from exc
    except ProfileError as exc:
        raise MicrotubuleProfileError(f"{where}: instrument profile: {exc}") from exc

    processing = _processing(data.get("processing", []), where)
    settings, exclude, margin = _analysis(dict(_table(data, "analysis", where)), where)
    spec_data = _table(data, "spec", where)
    _check_keys(spec_data, SPEC_KEYS, f"{where} [spec]")
    tracking = _table(data, "tracking", where)
    _check_keys(
        tracking,
        ("baseline_sessions", "metrics", "rules", "signal_warning_fraction"),
        f"{where} [tracking]",
    )
    baseline = tracking.get("baseline_sessions", 20)
    if isinstance(baseline, bool) or not isinstance(baseline, int) or baseline < 5:
        raise MicrotubuleProfileError(f"{where} tracking.baseline_sessions must be an integer ≥ 5")
    metrics, rules = _tracking_lists(tracking, where)
    fading = _number(
        tracking.get("signal_warning_fraction", 0.5), f"{where} tracking.signal_warning_fraction"
    )
    if not 0 < fading < 1:
        raise MicrotubuleProfileError(
            f"{where} tracking.signal_warning_fraction must be in (0, 1)"
        )
    return MicrotubuleProfile(
        id=profile_id,
        instrument=instrument,
        psf_profile_path=psf_path,
        sample=_sample(_table(data, "sample", where), where),
        roles=_roles(_table(data, "roles", where), where, instrument),
        processing=processing,
        pairs=_pairs(data.get("pair", []), where, processing),
        settings=settings,
        exclude_nucleus=exclude,
        nucleus_margin_um=margin,
        spec={k: _number(v, f"{where} spec.{k}") for k, v in spec_data.items()},
        baseline_sessions=baseline,
        tracking_metrics=metrics,
        tracking_rules=rules,
        signal_warning_fraction=fading,
        sha256=sha256,
    )


def _tracking_lists(
    tracking: Mapping[str, Any], where: str
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    from psfwidget.tracking.westgard import parse_rules

    from microtubulewidget.tracking.metrics import FIELD_METRICS, PAIR_METRICS

    metrics: tuple[str, ...] = ()
    if "metrics" in tracking:
        values = tracking["metrics"]
        if not isinstance(values, list) or not values:
            raise MicrotubuleProfileError(f"{where} tracking.metrics must be a non-empty list")
        unknown = sorted(set(map(str, values)) - set(FIELD_METRICS) - set(PAIR_METRICS))
        if unknown:
            raise MicrotubuleProfileError(f"{where} tracking.metrics: unknown metric(s) {unknown}")
        metrics = tuple(dict.fromkeys(map(str, values)))
    rules: tuple[str, ...] = ()
    if "rules" in tracking:
        values = tracking["rules"]
        if not isinstance(values, list):
            raise MicrotubuleProfileError(f"{where} tracking.rules must be a list of rule names")
        try:
            rules = tuple(r.value for r in parse_rules(values))
        except ValueError as exc:
            raise MicrotubuleProfileError(f"{where} tracking.rules: {exc}") from None
    return metrics, rules


def load_microtubule_profile(path: str | Path) -> MicrotubuleProfile:
    """Load a microtubule profile from a TOML file.

    Raises
    ------
    FileNotFoundError
        If the file does not exist.
    MicrotubuleProfileError
        If it is not valid TOML or not a valid profile.
    """
    path = Path(path)
    raw = path.read_bytes()
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise MicrotubuleProfileError(f"{path.name}: not valid TOML: {exc}") from exc
    return parse_profile(
        data, path.resolve().parent, path.name, sha256=hashlib.sha256(raw).hexdigest()
    )


def parse_profile_text(
    text: str, base_dir: str | Path, name: str = "profile"
) -> MicrotubuleProfile:
    """Check the text of a profile, as the profile editor does before saving (UI-04).

    Raises
    ------
    MicrotubuleProfileError
        If it is not valid TOML or not a valid profile.
    """
    raw = text.encode("utf-8")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise MicrotubuleProfileError(f"{name}: not valid TOML: {exc}") from exc
    return parse_profile(
        data, Path(base_dir).resolve(), name, sha256=hashlib.sha256(raw).hexdigest()
    )


PROFILE_TEMPLATE = """# Microtubule profile: see the user manual, section 5.
[profile]
id = "my-scope-mt"
psf_profile = "my-scope.toml"          # PSFWidget instrument profile, relative to this file

[sample]
product = "BPAE prepared slide"
mountant_ri = 1.46
tube_inner_nm = 12.5
tube_outer_nm = 30.0

[roles]
tubulin = { channel = "green", emission_nm = 515 }   # BODIPY FL
nucleus = { channel = "blue" }                       # DAPI

[[processing]]
id = "raw"
match = { enhancement = "none" }

[[processing]]
id = "sr"
match = { enhancement = "Airyscan" }
raw_required = true

[[pair]]
id = "confocal-vs-sr"
reference = { modality = "confocal", processing = "raw", pinhole_airy = 1.0 }
enhanced = { processing = "sr" }
max_time_min = 10

[analysis]
exclude_nucleus = true

[spec]
# lateral_width_nm_max = 260

[tracking]
baseline_sessions = 20
"""
"""A starting point for a new profile (UI-04)."""


def is_microtubule_profile(path: str | Path) -> bool:
    """Whether a TOML file is a microtubule profile (it has ``profile.psf_profile``)."""
    try:
        data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError):
        return False
    head = data.get("profile")
    return isinstance(head, dict) and "psf_profile" in head


__all__ = [
    "NONE_ENHANCEMENT",
    "PROFILE_TEMPLATE",
    "ROLES",
    "SPEC_KEYS",
    "MicrotubuleProfile",
    "MicrotubuleProfileError",
    "PairRule",
    "ProcessingRule",
    "Role",
    "Sample",
    "is_microtubule_profile",
    "load_microtubule_profile",
    "parse_profile",
    "parse_profile_text",
]
