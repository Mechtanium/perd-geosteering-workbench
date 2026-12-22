"""Synthetic geosteering of a horizontal lateral, ported from the GeoSteering Workbench.

The module needs only numpy, with lasio for uploaded LAS files. It holds the
synthetic geology, the gamma-ray (GR) sensor, the minimum-curvature survey
calculation, the bounded steering mechanics, three steering strategies, the
truth evaluator and the frozen robustness study of the original repository by
Tanner Eischen (https://github.com/Tanner-Eischen/GeoSteering, MIT licence).

The target layer has a centre depth that follows a regional dip and a smooth
step, the structural disturbance. A GR value converts to a signed distance
from the layer centre through a linear calibration

.. math::

    d = \\frac{GR - GR_c}{g}

where:

- :math:`d` is the distance below the layer centre in feet,
- :math:`GR` is the measured gamma ray in API units,
- :math:`GR_c` is the gamma ray at the layer centre,
- :math:`g` is the calibration gradient in API units per foot.

All depths are true vertical depths (TVD) in feet, positive downwards, and
all horizontal positions run eastwards from the vertical section of the well.
"""

from __future__ import annotations

import io
import json
import math
from dataclasses import asdict, dataclass, field, replace
from typing import Iterator

import numpy as np

SCENARIO_VERSION = "structural_dip_01-v1"
GR_CENTER_API = 80.0
GR_GRADIENT_API_PER_FT = 2.0
GR_NOISE_STD_API = 0.6
STRATEGIES = ("hold", "regional_plan", "guided")
STRATEGY_NAMES = {"hold": "Hold inclination", "regional_plan": "Offset-derived plan", "guided": "Observation-guided"}
MIN_INC_DEG, MAX_INC_DEG = 85.0, 95.0


# --------------------------------------------------------------------- geology
@dataclass(frozen=True)
class Scenario:
    """The synthetic field, with the defaults of the published case."""

    seed: int = 123
    kickoff_md_ft: float = 500.0
    landing_md_ft: float = 2000.0
    lateral_length_ft: float = 5000.0
    thickness_ft: float = 24.0
    regional_dip: float = 0.005
    disturbance_x_ft: float = 2800.0
    disturbance_width_ft: float = 300.0
    disturbance_height_ft: float = 25.0
    max_dls_deg_per_100ft: float = 3.0
    step_ft: float = 50.0

    def __post_init__(self) -> None:
        values = asdict(self)
        if not all(math.isfinite(float(v)) for v in values.values()):
            raise ValueError("Scenario values must be finite numbers.")
        if self.landing_md_ft <= self.kickoff_md_ft or self.kickoff_md_ft < 0:
            raise ValueError("landing_md_ft must exceed kickoff_md_ft, and kickoff_md_ft must not be negative.")
        for name in ("lateral_length_ft", "thickness_ft", "disturbance_width_ft", "max_dls_deg_per_100ft", "step_ft"):
            if values[name] <= 0:
                raise ValueError(f"{name} must be positive, not {values[name]}.")

    @property
    def landing_x_ft(self) -> float:
        """The horizontal offset of the landing point after a quarter-circle build."""
        return (self.landing_md_ft - self.kickoff_md_ft) * 2.0 / math.pi

    @property
    def landing_center_tvd_ft(self) -> float:
        return self.kickoff_md_ft + self.landing_x_ft

    @property
    def max_md_ft(self) -> float:
        return self.landing_md_ft + self.lateral_length_ft


def formation_top_base(x_ft, scenario: Scenario) -> tuple[np.ndarray, np.ndarray]:
    """The top and the base of the target layer at the horizontal positions ``x_ft``."""
    x = np.asarray(x_ft, dtype=float)
    u = np.clip((x - scenario.disturbance_x_ft) / scenario.disturbance_width_ft, 0.0, 1.0)
    disturbance = scenario.disturbance_height_ft * (3.0 * u**2 - 2.0 * u**3)
    center = scenario.landing_center_tvd_ft + scenario.regional_dip * (x - scenario.landing_x_ft) + disturbance
    return center - scenario.thickness_ft / 2.0, center + scenario.thickness_ft / 2.0


# ------------------------------------------------------------------ trajectory
def minimum_curvature(md, inc, azi, *, tvd0: float = 0.0, north0: float = 0.0, east0: float = 0.0) -> dict:
    """Positions of survey stations by the minimum-curvature method.

    ``md``, ``inc`` and ``azi`` are the measured depth in feet and the
    inclination and azimuth in degrees. The result holds arrays for ``tvd``,
    ``north``, ``east``, ``dogleg`` in degrees and ``dls`` in degrees per 100 ft.
    """
    md, inc_d, azi_d = (np.asarray(a, dtype=float) for a in (md, inc, azi))
    if md.ndim != 1 or not (len(md) == len(inc_d) == len(azi_d)) or len(md) == 0:
        raise ValueError("The survey needs equally long, nonempty columns of MD, inclination and azimuth.")
    if not np.isfinite(np.concatenate([md, inc_d, azi_d])).all():
        raise ValueError("The survey holds missing or infinite values. Remove those rows.")
    if np.any(np.diff(md) <= 0):
        raise ValueError("Survey MD must increase strictly from row to row. Sort the rows and remove duplicates.")
    if np.any((inc_d < 0) | (inc_d > 180)):
        raise ValueError("Inclination must lie between 0 and 180 degrees.")
    if np.any((azi_d < 0) | (azi_d >= 360)):
        raise ValueError("Azimuth must lie between 0 and 360 degrees.")
    inc, azi = np.radians(inc_d), np.radians(azi_d)
    n = len(md)
    tvd, north, east = np.full(n, float(tvd0)), np.full(n, float(north0)), np.full(n, float(east0))
    dogleg_deg, dls = np.zeros(n), np.zeros(n)
    for i in range(1, n):
        dm = md[i] - md[i - 1]
        i1, i2, a1, a2 = inc[i - 1], inc[i], azi[i - 1], azi[i]
        first = np.array([math.sin(i1) * math.cos(a1), math.sin(i1) * math.sin(a1), math.cos(i1)])
        second = np.array([math.sin(i2) * math.cos(a2), math.sin(i2) * math.sin(a2), math.cos(i2)])
        dogleg = 2.0 * math.atan2(float(np.linalg.norm(second - first)), float(np.linalg.norm(second + first)))
        if math.pi - dogleg < 1e-10:
            raise ValueError("Opposite survey directions have no unique minimum-curvature arc.")
        rf = 1.0 + dogleg * dogleg / 12.0 if abs(dogleg) < 1e-8 else (2.0 / dogleg) * math.tan(dogleg / 2.0)
        north[i] = north[i - 1] + dm / 2.0 * (math.sin(i1) * math.cos(a1) + math.sin(i2) * math.cos(a2)) * rf
        east[i] = east[i - 1] + dm / 2.0 * (math.sin(i1) * math.sin(a1) + math.sin(i2) * math.sin(a2)) * rf
        tvd[i] = tvd[i - 1] + dm / 2.0 * (math.cos(i1) + math.cos(i2)) * rf
        dogleg_deg[i] = math.degrees(dogleg)
        dls[i] = dogleg_deg[i] / dm * 100.0
    return {"md": md, "inc": inc_d, "azi": azi_d, "tvd": tvd, "north": north, "east": east,
            "dogleg": dogleg_deg, "dls": dls}


def landing_stations(scenario: Scenario) -> list[dict]:
    """The planned vertical section and constant-rate build to 90 degrees, eastwards."""
    md = np.unique(np.append(np.arange(0.0, scenario.landing_md_ft, 50.0),
                             [scenario.kickoff_md_ft, scenario.landing_md_ft]))
    inc = np.clip((md - scenario.kickoff_md_ft) / (scenario.landing_md_ft - scenario.kickoff_md_ft), 0, 1) * 90.0
    t = minimum_curvature(md, inc, np.full(len(md), 90.0))
    return [station_of(t, i) for i in range(len(md))]


def station_of(t: dict, i: int) -> dict:
    return {"md_ft": float(t["md"][i]), "inc_deg": float(t["inc"][i]), "azi_deg": float(t["azi"][i]),
            "tvd_ft": float(t["tvd"][i]), "north_ft": float(t["north"][i]), "east_ft": float(t["east"][i]),
            "x_ft": float(t["east"][i]), "dls_deg_per_100ft": float(t["dls"][i])}


def advance_station(previous: dict, action: str, step_ft: float, max_dls: float,
                    target_inc_deg: float | None = None) -> tuple[dict, dict]:
    """One drilled step under a HOLD, BUILD or DROP command, limited by the dogleg and inclination bounds."""
    if action not in {"HOLD", "BUILD", "DROP"}:
        raise ValueError("The action must be HOLD, BUILD or DROP.")
    if step_ft <= 0 or max_dls <= 0:
        raise ValueError("Step length and dogleg limit must be positive.")
    inc = previous["inc_deg"]
    max_change = max_dls * step_ft / 100.0
    requested = inc if action == "HOLD" else inc + (max_change if action == "BUILD" else -max_change)
    if target_inc_deg is not None and action != "HOLD":
        requested = float(target_inc_deg)
        if (action == "BUILD" and requested < inc) or (action == "DROP" and requested > inc):
            raise ValueError("The target inclination contradicts the action.")
    effective = max(MIN_INC_DEG, min(MAX_INC_DEG, max(inc - max_change, min(inc + max_change, requested))))
    t = minimum_curvature([0.0, step_ft], [inc, effective], [previous["azi_deg"]] * 2)
    station = {
        "md_ft": previous["md_ft"] + step_ft, "inc_deg": effective, "azi_deg": previous["azi_deg"],
        "tvd_ft": previous["tvd_ft"] + float(t["tvd"][1]), "north_ft": previous["north_ft"] + float(t["north"][1]),
        "east_ft": previous["east_ft"] + float(t["east"][1]), "x_ft": previous["east_ft"] + float(t["east"][1]),
        "dls_deg_per_100ft": float(t["dls"][1]),
    }
    clipped = abs(effective - requested) > 1e-9
    return station, {"action": action, "requested_inc_deg": requested, "effective_inc_deg": effective,
                     "clipped": clipped}


# ---------------------------------------------------------------------- sensor
@dataclass(frozen=True)
class Sensor:
    """The synthetic GR instrument of the robustness study."""

    gradient_api_per_ft: float = 2.0
    bias_api: float = 0.0
    noise_std_api: float = 0.6
    clip_min_api: float = 20.0
    clip_max_api: float = 160.0
    missing_probability: float = 0.0
    delay_steps: int = 0

    def __post_init__(self) -> None:
        if self.gradient_api_per_ft <= 0 or self.noise_std_api < 0 or not 0 <= self.missing_probability <= 1:
            raise ValueError("The sensor needs a positive gradient, a nonnegative noise and a probability in [0, 1].")
        if self.clip_max_api <= self.clip_min_api or self.delay_steps < 0:
            raise ValueError("The clipping maximum must exceed the minimum, and the delay must not be negative.")


def observed_center_tvd(tvd_ft: float, gr_api: float, gr_center: float = GR_CENTER_API,
                        gr_gradient: float = GR_GRADIENT_API_PER_FT) -> float:
    """The layer centre implied by one GR reading under the public calibration."""
    return tvd_ft - (gr_api - gr_center) / gr_gradient


def case_study_reading(station: dict, scenario: Scenario, seed: int, step_index: int) -> float:
    """The GR reading of the published case study, with the original step-keyed noise stream."""
    stream_seed = int(np.random.SeedSequence([seed, step_index]).generate_state(1)[0])
    rng = np.random.default_rng(stream_seed)
    top, base = formation_top_base(station["x_ft"], scenario)
    relative = station["tvd_ft"] - float((top + base) / 2.0)
    return float(np.clip(GR_CENTER_API + GR_GRADIENT_API_PER_FT * relative, 20.0, 160.0)
                 + rng.normal(0.0, GR_NOISE_STD_API, 1)[0])


def study_reading(station: dict, scenario: Scenario, sensor: Sensor, seed: int, step_index: int) -> dict:
    """One reading of the robustness-study instrument, with its flags for missing and clipped values."""
    rng = np.random.default_rng(np.random.SeedSequence([seed, step_index, 7183]))
    normal, uniform = float(rng.normal()), float(rng.uniform())
    top, base = formation_top_base(station["x_ft"], scenario)
    raw = 80.0 + sensor.bias_api + sensor.gradient_api_per_ft * (station["tvd_ft"] - float((top + base) / 2))
    saturated = raw <= sensor.clip_min_api or raw >= sensor.clip_max_api
    gr = float(np.clip(raw, sensor.clip_min_api, sensor.clip_max_api) + sensor.noise_std_api * normal)
    missing = uniform < sensor.missing_probability
    return {"delivered_step": step_index + sensor.delay_steps, "x_ft": station["x_ft"], "tvd_ft": station["tvd_ft"],
            "GR": None if missing else gr, "missing": missing, "saturated": saturated}


# ------------------------------------------------------------------ strategies
def guided_command(station: dict, observations: list[dict], gr_center: float = GR_CENTER_API,
                   gr_gradient: float = GR_GRADIENT_API_PER_FT) -> tuple[str, float]:
    """The feedback rule of the original, from the observed layer position only.

    The rule fits the trend of the last six observed centres, adds the depth
    error divided by 150 ft, limits the slope to 0.08 and turns the slope into
    a target inclination. A change below 0.03 degrees counts as HOLD.
    """
    current = observations[-1]
    center = observed_center_tvd(current["tvd_ft"], current["GR"], gr_center, gr_gradient)
    recent = observations[-6:]
    if len(recent) >= 3:
        x = np.array([o["x_ft"] for o in recent])
        y = np.array([observed_center_tvd(o["tvd_ft"], o["GR"], gr_center, gr_gradient) for o in recent])
        slope = float(np.polyfit(x - x[-1], y, 1)[0])
    else:
        slope = 0.0
    desired_slope = np.clip(slope + (center - station["tvd_ft"]) / 150.0, -0.08, 0.08)
    desired_inc = math.degrees(math.acos(float(desired_slope)))
    delta = desired_inc - station["inc_deg"]
    return ("HOLD" if abs(delta) < 0.03 else ("BUILD" if delta > 0 else "DROP")), float(desired_inc)


def offset_evidence(scenario: Scenario) -> dict:
    """A straight-line layer centre fitted to marker picks at the three offset wells, at x of 0, 500 and 900 ft."""
    x = np.array([0.0, 500.0, 900.0])
    top, base = formation_top_base(x, scenario)
    slope, intercept = np.polyfit(x, (top + base) / 2, 1)
    return {"slope": float(slope), "intercept_ft": float(intercept)}


def regional_command(station: dict, regional: dict) -> tuple[str, float]:
    """The same feedback rule, aimed at the offset-derived plane instead of observed GR."""
    center = regional["slope"] * station["x_ft"] + regional["intercept_ft"]
    desired_slope = np.clip(regional["slope"] + (center - station["tvd_ft"]) / 150.0, -0.08, 0.08)
    target = math.degrees(math.acos(float(desired_slope)))
    delta = target - station["inc_deg"]
    return ("HOLD" if abs(delta) < 0.03 else ("BUILD" if delta > 0 else "DROP")), target


# ------------------------------------------------------------------ evaluation
def evaluate(stations: list[dict], scenario: Scenario, integration_step_ft: float = 1.0) -> dict:
    """The share of the lateral inside the true layer, with exact boundary crossings on a 1-ft MD grid."""
    md_s = np.array([s["md_ft"] for s in stations])
    order = np.argsort(md_s)
    md_s = md_s[order]
    x_s = np.array([stations[i]["x_ft"] for i in order])
    tvd_s = np.array([stations[i]["tvd_ft"] for i in order])
    dls_s = np.array([stations[i].get("dls_deg_per_100ft", 0.0) for i in order])
    start, end = max(scenario.landing_md_ft, md_s.min()), min(scenario.max_md_ft, md_s.max())
    if end < scenario.max_md_ft - 1e-8:
        raise ValueError("The evaluation needs a completed lateral.")
    md = np.linspace(start, end, max(2, int(np.ceil((end - start) / integration_step_ft)) + 1))
    x, tvd = np.interp(md, md_s, x_s), np.interp(md, md_s, tvd_s)
    top, base = formation_top_base(x, scenario)
    a, b = tvd - top, base - tvd
    length = np.diff(md)
    lo, hi = np.zeros_like(length), np.ones_like(length)
    valid = np.ones_like(length, dtype=bool)
    for clearance in (a, b):
        left, slope = clearance[:-1], clearance[1:] - clearance[:-1]
        crossing = np.divide(-left, slope, out=np.zeros_like(left), where=slope != 0)
        lo = np.where(slope > 0, np.maximum(lo, crossing), lo)
        hi = np.where(slope < 0, np.minimum(hi, crossing), hi)
        valid &= (slope != 0) | (left >= 0)
    fractions = np.where(valid, np.maximum(0.0, np.minimum(1.0, hi) - np.maximum(0.0, lo)), 0.0)
    in_zone = float(np.dot(length, fractions))
    distance = np.abs(tvd - (top + base) / 2.0)
    lateral = (md_s > start) & (md_s <= end)
    return {
        "percent_in_zone": 100.0 * in_zone / (end - start),
        "avg_center_distance_ft": float(np.sum(length * (distance[:-1] + distance[1:]) / 2.0) / (end - start)),
        "max_overshoot_ft": float(np.maximum(np.maximum(-a, -b), 0.0).max()),
        "max_dls_deg_per_100ft": float(dls_s[lateral].max()) if lateral.any() else 0.0,
    }


# ------------------------------------------------------------------------ runs
@dataclass
class Step:
    """One decision along a simulated lateral."""

    step: int
    md_ft: float
    x_ft: float
    tvd_ft: float
    top_ft: float
    base_ft: float
    gr_api: float
    action: str
    inc_deg: float


@dataclass
class Run:
    strategy: str
    stations: list[dict]
    steps: list[Step] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)


def simulate_case_study(strategy: str = "guided", scenario: Scenario | None = None, seed: int = 123) -> Iterator[Step | Run]:
    """The published causal comparison of the original, one strategy at a time.

    The steps are yielded as they are drilled, and the finished run comes last.
    The guided strategy uses all readings, as in the original case study.
    """
    if strategy not in STRATEGIES:
        raise ValueError(f"strategy must be one of {', '.join(STRATEGIES)}, not {strategy!r}.")
    scenario = scenario or Scenario(seed=seed)
    regional = offset_evidence(scenario)
    stations = landing_stations(scenario)
    station, observations, run = stations[-1], [], Run(strategy, stations)
    index = 0
    while station["md_ft"] < scenario.max_md_ft - 1e-9:
        gr = case_study_reading(station, scenario, seed, index)
        observations.append({**station, "GR": gr})
        if strategy == "hold":
            action, target = "HOLD", station["inc_deg"]
        elif strategy == "guided":
            action, target = guided_command(station, observations)
        else:
            action, target = regional_command(station, regional)
        top, base = formation_top_base(station["x_ft"], scenario)
        step = Step(index, station["md_ft"], station["x_ft"], station["tvd_ft"], float(top), float(base), gr, action,
                    station["inc_deg"])
        run.steps.append(step)
        yield step
        station, _ = advance_station(station, action, min(scenario.step_ft, scenario.max_md_ft - station["md_ft"]),
                                     scenario.max_dls_deg_per_100ft, target)
        stations.append(station)
        index += 1
    run.metrics = evaluate(stations, scenario)
    yield run


def run_case_study(strategy: str = "guided", scenario: Scenario | None = None, seed: int = 123) -> Run:
    *_, run = simulate_case_study(strategy, scenario, seed)
    return run


def run_trial(geology: dict, sensor: Sensor, seed: int, strategy: str) -> dict:
    """One trial of the robustness study, with the validity gate of the original.

    The guided strategy holds when a step delivers no usable reading, and a
    delayed reading keeps the position at which it was acquired.
    """
    if strategy not in STRATEGIES:
        raise ValueError(f"strategy must be one of {', '.join(STRATEGIES)}, not {strategy!r}.")
    scenario = Scenario(**geology, seed=seed)
    regional = offset_evidence(scenario)
    stations = landing_stations(scenario)
    station, history, pending, step = stations[-1], [], [], 0
    while station["md_ft"] < scenario.max_md_ft - 1e-9:
        pending.append(study_reading(station, scenario, sensor, seed, step))
        delivered = [item for item in pending if item["delivered_step"] == step]
        pending = [item for item in pending if item["delivered_step"] > step]
        usable = [item for item in delivered if not item["missing"] and not item["saturated"]]
        history.extend(usable)
        if strategy == "hold" or (strategy == "guided" and not usable):
            action, target = "HOLD", station["inc_deg"]
        elif strategy == "guided":
            action, target = guided_command(station, history)
        else:
            action, target = regional_command(station, regional)
        station, _ = advance_station(station, action, min(scenario.step_ft, scenario.max_md_ft - station["md_ft"]),
                                     scenario.max_dls_deg_per_100ft, target)
        stations.append(station)
        step += 1
    return evaluate(stations, scenario)


# The frozen cases of case_studies/robustness_v1/manifest.json in the original.
# The development cases served the design of the controller. The evaluation
# cases and seeds were declared before the study and are held out.
DEVELOPMENT_SEEDS = (101, 103)
EVALUATION_SEEDS = (1001, 1003, 1007, 1009, 1013)
STUDY_CASES = {
    "dev_reference": ("development", {}, {}),
    "dev_flat": ("development", {"regional_dip": 0.0, "disturbance_height_ft": 0.0}, {}),
    "eval_reverse": ("evaluation", {"regional_dip": -0.008, "disturbance_height_ft": -18.0, "disturbance_width_ft": 450.0}, {}),
    "eval_steep": ("evaluation", {"regional_dip": 0.014, "disturbance_height_ft": 18.0, "disturbance_width_ft": 500.0,
                                  "thickness_ft": 18.0}, {"noise_std_api": 1.2}),
    "eval_bias": ("evaluation", {"regional_dip": 0.006, "disturbance_height_ft": 32.0, "disturbance_width_ft": 250.0,
                                 "thickness_ft": 16.0}, {"bias_api": 12.0, "noise_std_api": 3.0}),
    "eval_gradient": ("evaluation", {"regional_dip": 0.009, "disturbance_height_ft": -22.0,
                                     "disturbance_width_ft": 400.0, "thickness_ft": 20.0},
                      {"gradient_api_per_ft": 1.2, "bias_api": -4.0, "noise_std_api": 2.0}),
    "eval_missing": ("evaluation", {"regional_dip": 0.004, "disturbance_height_ft": 35.0, "disturbance_width_ft": 200.0,
                                    "thickness_ft": 20.0}, {"missing_probability": 0.35, "noise_std_api": 2.0}),
    "eval_delay": ("evaluation", {"regional_dip": 0.007, "disturbance_height_ft": 30.0, "disturbance_width_ft": 150.0,
                                  "thickness_ft": 16.0}, {"delay_steps": 3, "noise_std_api": 1.2}),
    "eval_thin_sharp": ("evaluation", {"regional_dip": -0.004, "disturbance_height_ft": 38.0,
                                       "disturbance_width_ft": 80.0, "thickness_ft": 8.0}, {"noise_std_api": 2.0}),
    "eval_saturation": ("evaluation", {"regional_dip": 0.006, "disturbance_height_ft": 85.0,
                                       "disturbance_width_ft": 120.0, "thickness_ft": 14.0},
                        {"noise_std_api": 2.0, "clip_min_api": 60.0, "clip_max_api": 105.0}),
}


def random_cases(count: int = 30, seed: int = 2026) -> list[tuple[str, dict, dict]]:
    """Random geologies and sensors, drawn independently of the original study.

    The draws cover a dip of -0.012 to 0.012, a disturbance of -40 to 40 ft
    with a width of 80 to 500 ft between x of 1,500 and 5,500 ft, a thickness
    of 10 to 30 ft and a GR noise of 0.6 to 2.0 API.
    """
    rng = np.random.default_rng(seed)
    cases = []
    for index in range(count):
        geology = {"regional_dip": float(rng.uniform(-0.012, 0.012)),
                   "disturbance_height_ft": float(rng.uniform(-40, 40)),
                   "disturbance_width_ft": float(rng.uniform(80, 500)),
                   "disturbance_x_ft": float(rng.uniform(1500, 5500)),
                   "thickness_ft": float(rng.uniform(10, 30))}
        cases.append((f"random_{index + 1:02d}", geology, {"noise_std_api": float(rng.uniform(0.6, 2.0))}))
    return cases


def study_trials(split: str = "evaluation") -> Iterator[tuple[str, int, str, float]]:
    """The trials of one split, as (case, seed, strategy, percent in zone).

    The split ``random`` runs 30 random cases of ``random_cases`` with the
    evaluation seeds 1001, 1003 and 1007.
    """
    if split == "random":
        for case, geology, sensor in random_cases():
            for seed in EVALUATION_SEEDS[:3]:
                for strategy in STRATEGIES:
                    yield case, seed, strategy, run_trial(geology, Sensor(**sensor), seed, strategy)["percent_in_zone"]
        return
    if split not in {"evaluation", "development"}:
        raise ValueError(f"split must be 'evaluation', 'development' or 'random', not {split!r}.")
    seeds = EVALUATION_SEEDS if split == "evaluation" else DEVELOPMENT_SEEDS
    for case, (case_split, geology, sensor) in STUDY_CASES.items():
        if case_split != split:
            continue
        for seed in seeds:
            for strategy in STRATEGIES:
                yield case, seed, strategy, run_trial(geology, Sensor(**sensor), seed, strategy)["percent_in_zone"]


# ---------------------------------------------------------------- one real well
LAS_GR_NAMES = ("GR", "GAMMA", "GRC", "GR_EDTC", "GRD", "SGR", "CGR")


def read_las(content: bytes, curve: str = "") -> tuple[np.ndarray, np.ndarray, str]:
    """The depth and GR columns of a LAS file, as (MD in ft, GR, curve name)."""
    import lasio

    if not content:
        raise ValueError("The LAS file is empty. Upload a LAS 2.0 file with a depth and a GR curve.")
    try:
        las = lasio.read(io.StringIO(content.decode("utf-8", errors="replace")), ignore_header_errors=True)
    except Exception as error:  # lasio raises many kinds of errors
        raise ValueError(f"The LAS file does not parse ({error}). Upload a LAS 2.0 file.") from None
    names = [c.mnemonic.upper() for c in las.curves]
    if len(names) < 2:
        raise ValueError("The LAS file needs a depth curve and at least one log curve.")
    wanted = curve.strip().upper()
    if wanted:
        if wanted not in names:
            raise ValueError(f"The LAS file has no curve {wanted}. Its curves are {', '.join(names)}.")
        name = wanted
    else:
        name = next((n for n in LAS_GR_NAMES if n in names), "")
        if not name:
            raise ValueError(f"No GR curve found among {', '.join(names)}. Name the curve in gr_curve.")
    depth = np.asarray(las.index, dtype=float)
    unit = (las.curves[0].unit or "").strip().upper()
    if unit in {"M", "METRE", "METER", "METRES", "METERS"}:
        depth = depth / 0.3048
    gr = np.asarray(las[names.index(name)], dtype=float)
    keep = np.isfinite(depth) & np.isfinite(gr)
    if keep.sum() < 2:
        raise ValueError(f"The curve {name} holds fewer than two valid samples.")
    order = np.argsort(depth[keep])
    return depth[keep][order], gr[keep][order], name


def read_survey(text: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """MD in ft, inclination and azimuth in degrees from a CSV text with the columns md_ft, inc_deg and azi_deg."""
    import csv

    rows = list(csv.reader(io.StringIO(text.strip())))
    if len(rows) < 3:
        raise ValueError("The survey CSV needs a header row and at least two stations.")
    header = [h.strip().lower() for h in rows[0]]
    try:
        columns = [header.index(name) for name in ("md_ft", "inc_deg", "azi_deg")]
    except ValueError:
        raise ValueError(f"The survey CSV needs the columns md_ft, inc_deg and azi_deg, not {', '.join(header)}.") from None
    try:
        values = np.array([[float(row[c]) for c in columns] for row in rows[1:] if any(cell.strip() for cell in row)])
    except (ValueError, IndexError):
        raise ValueError("The survey CSV holds a row with a missing or non-numeric value.") from None
    return values[:, 0], values[:, 1], values[:, 2]


@dataclass
class WellDecision:
    md_ft: float
    x_ft: float
    tvd_ft: float
    inc_deg: float
    median_gr_api: float
    distance_below_center_ft: float
    center_tvd_ft: float
    status: str
    action: str
    target_inc_deg: float


def steer_well(las: bytes, survey_csv: str, *, gr_curve: str = "", gr_center: float = GR_CENTER_API,
               gr_gradient: float = GR_GRADIENT_API_PER_FT, gr_min: float = 22.0, gr_max: float = 158.0,
               start_md_ft: float = 0.0, step_ft: float = 50.0, window_ft: float = 20.0,
               section_azimuth_deg: float = 90.0, tie_in_tvd_ft: float = 0.0) -> Iterator[WellDecision]:
    """A station-by-station replay of steering advice on one recorded well.

    At decision points every ``step_ft`` from ``start_md_ft``, the GR samples
    of the last ``window_ft`` give the median distance from the layer centre
    under the calibration, and the guided rule turns the history of centres
    into an action. Readings outside ``gr_min`` and ``gr_max`` count as
    saturated and give only a direction. The advice documents an
    interpretation and does not change the recorded path.
    """
    for name, value in (("gr_gradient", gr_gradient), ("step_ft", step_ft), ("window_ft", window_ft)):
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be a positive number, not {value}.")
    if not gr_max > gr_min:
        raise ValueError("gr_max must exceed gr_min.")
    if not 0 <= section_azimuth_deg < 360:
        raise ValueError("section_azimuth_deg must lie between 0 and 360 degrees.")
    md_log, gr_log, _ = read_las(las, gr_curve)
    md_s, inc_s, azi_s = read_survey(survey_csv)
    t = minimum_curvature(md_s, inc_s, azi_s, tvd0=tie_in_tvd_ft)
    az = math.radians(section_azimuth_deg)
    section = t["north"] * math.cos(az) + t["east"] * math.sin(az)
    first = max(start_md_ft, md_s[0], md_log[0])
    last = min(md_s[-1], md_log[-1])
    if last <= first:
        raise ValueError(f"The log and the survey overlap only up to MD {last:.0f} ft, before the start at {first:.0f} ft. "
                         "Lower start_md_ft or check the depth units.")
    history: list[dict] = []
    for md in np.arange(first + step_ft, last + 1e-9, step_ft):
        window = (md_log > md - window_ft) & (md_log <= md)
        if not window.any():
            continue
        sample_md, gr = md_log[window], gr_log[window]
        tvd_samples = np.interp(sample_md, md_s, t["tvd"])
        x_samples = np.interp(sample_md, md_s, section)
        station = {"md_ft": float(md), "x_ft": float(np.interp(md, md_s, section)),
                   "tvd_ft": float(np.interp(md, md_s, t["tvd"])), "inc_deg": float(np.interp(md, md_s, inc_s))}
        valid = (gr > gr_min) & (gr < gr_max)
        median_gr = float(np.median(gr))
        if valid.any():
            relative = (gr[valid] - gr_center) / gr_gradient
            distance = float(np.median(relative))
            center = float(np.median(tvd_samples[valid] - relative))
            history.append({"x_ft": float(np.median(x_samples[valid])), "tvd_ft": center + distance,
                            "GR": gr_center + gr_gradient * distance})
            action, target = guided_command(station, history, gr_center, gr_gradient)
            status = "calibrated"
        else:
            distance, center = math.nan, math.nan
            action = "DROP" if median_gr < gr_center else "BUILD"
            # Low GR means the bit is above the centre, so it should go deeper.
            target = station["inc_deg"] + (-1.0 if action == "DROP" else 1.0)
            status = "saturated"
        yield WellDecision(station["md_ft"], station["x_ft"], station["tvd_ft"], station["inc_deg"], median_gr,
                           distance, center, status, action, float(target))


def example_well() -> tuple[bytes, str]:
    """The bundled synthetic active well of the published scenario, as (LAS bytes, survey CSV text)."""
    from pathlib import Path

    folder = Path(__file__).resolve().parent / "examples" / "active_01"
    return (folder / "logs.las").read_bytes(), (folder / "survey.csv").read_text()


def scenario_from_json(text: str) -> Scenario:
    """A scenario from a JSON object of overrides, such as {"disturbance_height_ft": -20}."""
    if not text.strip():
        return Scenario()
    try:
        overrides = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"The scenario is not valid JSON ({error.msg}).") from None
    if not isinstance(overrides, dict):
        raise ValueError("The scenario must be a JSON object of field names and numbers.")
    allowed = set(asdict(Scenario()))
    unknown = set(overrides) - allowed
    if unknown:
        raise ValueError(f"Unknown scenario fields {', '.join(sorted(unknown))}. Use {', '.join(sorted(allowed))}.")
    return replace(Scenario(), **{k: float(v) if k != "seed" else int(v) for k, v in overrides.items()})
