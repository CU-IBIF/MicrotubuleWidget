"""Control charts, Westgard rules, and the signal covariate (TRK-03, TRK-05).

Baselines, Westgard evaluation, events, re-baselining, and charts are
PSFWidget's (:mod:`psfwidget.tracking.control`, :mod:`psfwidget.tracking.chart`);
this module feeds them the microtubule results and adds the profile's spec
limits as chart lines and the slide-fading warning.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace

from psfwidget.tracking.control import ControlSeries, SpecLine, control_series
from psfwidget.tracking.settings import TrackingSettings
from psfwidget.tracking.westgard import ALL_RULES, parse_rules

from microtubulewidget.profiles import MicrotubuleProfile
from microtubulewidget.tracking.metrics import PAIR_METRICS, SIGNAL_METRIC, TRACKED_BY_DEFAULT
from microtubulewidget.tracking.store import MTConfiguration, PairConfiguration, ResultsStore

SEVERITY_ORDER = {"none": 0, "ok": 1, "warning": 2, "rejection": 3}
DEFAULT_SIGNAL_FRACTION = 0.5
MIN_SIGNAL_RESULTS = 3
"""Earlier results a signal warning needs while the baseline is collected."""
PAIR_TRACKED_BY_DEFAULT: tuple[str, ...] = ("improvement_lateral", "improvement_axial")

_SPEC_OF_METRIC = {
    "lateral_width_mean": ("lateral_width_nm_max", "max"),
    "axial_width_mean": ("axial_width_nm_max", "max"),
    "ratio_lateral_predicted": ("ratio_lateral_max", "max"),
    "ratio_axial_predicted": ("ratio_axial_max", "max"),
    "improvement_lateral": ("improvement_lateral_min", "min"),
    "improvement_axial": ("improvement_axial_min", "min"),
}


def tracking_settings(
    profile: MicrotubuleProfile | None = None, *, metrics: Sequence[str] = ()
) -> TrackingSettings:
    """PSFWidget tracking settings from a microtubule profile's ``[tracking]``."""
    chosen = tuple(metrics) or (profile.tracking_metrics if profile else ()) or TRACKED_BY_DEFAULT
    rules = (
        parse_rules(profile.tracking_rules) if profile and profile.tracking_rules else ALL_RULES
    )
    return TrackingSettings(
        baseline_sessions=profile.baseline_sessions if profile else 20,
        metrics=chosen,
        rules=rules,
    )


def spec_line(metric: str, spec: Mapping[str, float] | None) -> SpecLine | None:
    """Return the profile's spec limit that applies to ``metric``, as a chart line."""
    if not spec or metric not in _SPEC_OF_METRIC:
        return None
    key, kind = _SPEC_OF_METRIC[metric]
    if key not in spec:
        return None
    value = float(spec[key])
    return SpecLine(value, kind, f"spec {'≤' if kind == 'max' else '≥'} {value:g}")


def field_series(
    store: ResultsStore,
    configuration: MTConfiguration,
    metric: str,
    settings: TrackingSettings | None = None,
    spec: Mapping[str, float] | None = None,
) -> ControlSeries:
    """Control series of one metric of one configuration (TRK-03)."""
    series = control_series(
        configuration.to_psf(),
        metric,
        store.points(configuration, metric),
        store.events(configuration),
        settings,
    )
    return replace(series, spec=spec_line(metric, spec))


def pair_series(
    store: ResultsStore,
    configuration: PairConfiguration,
    metric: str,
    settings: TrackingSettings | None = None,
    spec: Mapping[str, float] | None = None,
) -> ControlSeries:
    """Control series of one metric of one pair configuration (TRK-03)."""
    series = control_series(
        configuration.to_psf(),
        metric,
        store.pair_points(configuration, metric),
        store.events(configuration),
        settings,
    )
    return replace(series, spec=spec_line(metric, spec))


def signal_warning(series: ControlSeries, fraction: float = DEFAULT_SIGNAL_FRACTION) -> str | None:
    """Warn when the latest signal level is below ``fraction`` of its baseline (TRK-05)."""
    latest = series.latest
    if latest is None or latest.session.value is None:
        return None
    baseline = series.segments[latest.segment].baseline
    if baseline is not None:
        reference = baseline.mean
    else:  # still collecting, or no spread: the mean of the earlier baseline results
        earlier = [
            p.session.value
            for p in series.points
            if p.segment == latest.segment
            and p.in_baseline
            and p is not latest
            and not p.session.excluded
            and p.session.value is not None
        ]
        if len(earlier) < MIN_SIGNAL_RESULTS:
            return None
        reference = sum(earlier) / len(earlier)
    if reference <= 0:
        return None
    level = latest.session.value / reference
    if level >= fraction:
        return None
    return (
        f"signal level {100 * level:.0f}% of its baseline (below {100 * fraction:.0f}%): the "
        "slide may be fading; widths stay comparable, but plan a new slide (TRK-05)"
    )


def _line(series: ControlSeries, metric: str) -> tuple[str | None, str]:
    latest = series.latest
    if latest is None or latest.session.value is None:
        return None, "none"
    state = latest.severity
    z = "" if latest.z is None else f"  z {latest.z:+.2f}"
    rules = ", ".join(sorted(r.value for r in latest.violations))
    segment = series.segments[latest.segment]
    label = {"none": segment.status, "ok": "ok"}.get(state, state.upper())
    if state != "none" and segment.baseline is not None and segment.baseline.provisional:
        label += " (limits provisional)"
    spec = series.spec
    if spec is not None:
        value = latest.session.value
        ok = value <= spec.value if spec.kind == "max" else value >= spec.value
        label += f"; {spec.label} {'pass' if ok else 'FAIL'}"
    text = (
        f"  {metric:24} {latest.session.value:>10.4g}{z:<10}  {label}"
        f"{f' ({rules})' if rules else ''}"
    )
    return text, state


def status_lines(
    store: ResultsStore,
    configurations: Sequence[MTConfiguration],
    pair_configurations: Sequence[PairConfiguration] = (),
    *,
    profile: MicrotubuleProfile | None = None,
    metrics: Sequence[str] = (),
) -> tuple[list[str], str]:
    """Return a status report and the worst severity of any latest result."""
    settings = tracking_settings(profile, metrics=metrics)
    spec = profile.spec if profile else None
    fraction = profile.signal_warning_fraction if profile else DEFAULT_SIGNAL_FRACTION
    lines: list[str] = []
    worst = "none"
    for configuration in configurations:
        sessions = store.sessions_of(configuration)
        lines.append(f"{configuration.label}  ({len(sessions)} sessions)")
        for metric in settings.metrics:
            if metric in PAIR_METRICS:
                continue
            series = field_series(store, configuration, metric, settings, spec)
            text, state = _line(series, metric)
            if text is None:
                continue
            lines.append(text)
            if SEVERITY_ORDER[state] > SEVERITY_ORDER[worst]:
                worst = state
        signal = field_series(store, configuration, SIGNAL_METRIC, settings)
        warning = signal_warning(signal, fraction)
        if warning:
            lines.append(f"  warning: {warning}")
            worst = max(worst, "warning", key=SEVERITY_ORDER.__getitem__)
        lines.append("")
    pair_metrics = [m for m in settings.metrics if m in PAIR_METRICS] or list(
        PAIR_TRACKED_BY_DEFAULT
    )
    for pair_configuration in pair_configurations:
        count = len(store.pairs_of(pair_configuration))
        lines.append(f"{pair_configuration.label}  ({count} pairs)")
        for metric in pair_metrics:
            series = pair_series(store, pair_configuration, metric, settings, spec)
            text, state = _line(series, metric)
            if text is None:
                continue
            lines.append(text)
            if SEVERITY_ORDER[state] > SEVERITY_ORDER[worst]:
                worst = state
        lines.append("")
    return lines, worst


__all__ = [
    "DEFAULT_SIGNAL_FRACTION",
    "PAIR_TRACKED_BY_DEFAULT",
    "SEVERITY_ORDER",
    "field_series",
    "pair_series",
    "signal_warning",
    "spec_line",
    "status_lines",
    "tracking_settings",
]
