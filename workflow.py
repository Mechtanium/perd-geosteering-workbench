"""Geosteering Workbench as a PERD workflow.

The operations serve the synthetic geosteering method of Tanner Eischen's
GeoSteering Workbench. ``case_study`` drills the published lateral with three
strategies, ``robustness_study`` repeats the held-out study of the original,
``steer_well`` replays steering advice on one uploaded well, ``score_plan``
scores a planned survey against the synthetic geology and ``advise`` answers
a live stream of survey and GR readings. The method lives in ``geosteer.py``.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import math
import threading
from typing import Any, AsyncIterator, Iterator

from perd_worker import WorkflowData, WorkflowStreamInput, WorkflowStreamOutput, workflow

from las_files import las_of
from user_files import table_of

#: The value of fields without a calibrated answer, as in the LAS convention.
NULL = -999.25


def _check(name: str, value: float, low: float, high: float) -> None:
    if not (math.isfinite(value) and low <= value <= high):
        raise ValueError(f"{name} must lie between {low} and {high}, not {value}.")


async def _from_thread(items: Iterator[Any]) -> AsyncIterator[Any]:
    """Run a blocking iterator in a thread, so the worker stays responsive.

    The thread stops at its next item after the caller cancels the job.
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[Any] = asyncio.Queue()
    cancelled = threading.Event()
    finished = object()

    def work() -> None:
        try:
            for item in items:
                if cancelled.is_set():
                    return
                loop.call_soon_threadsafe(queue.put_nowait, item)
        finally:
            if not cancelled.is_set():
                loop.call_soon_threadsafe(queue.put_nowait, finished)

    task = asyncio.ensure_future(asyncio.to_thread(work))
    try:
        while (item := await queue.get()) is not finished:
            yield item
        await task  # raises the error of the thread, if any
    finally:
        cancelled.set()


def _case_rows(seed: int, scenario_json: str) -> Iterator[tuple]:
    import geosteer as g

    scenario = g.scenario_from_json(scenario_json)
    scenario = dataclasses.replace(scenario, seed=seed)
    for strategy in g.STRATEGIES:
        for item in g.simulate_case_study(strategy, scenario, seed):
            if isinstance(item, g.Step):
                yield ("step", strategy, item.step, item.md_ft, item.x_ft, item.tvd_ft, item.top_ft, item.base_ft,
                       item.gr_api, item.inc_deg, item.action)
            else:
                m = item.metrics
                yield ("score", strategy, 0, m["percent_in_zone"], m["avg_center_distance_ft"], m["max_overshoot_ft"],
                       m["max_dls_deg_per_100ft"], 0.0, 0.0, 0.0, g.STRATEGY_NAMES[strategy])


@workflow.output_stream
async def case_study(
    seed: int = 123, scenario_json: str = ""
) -> WorkflowStreamOutput[str, str, int, float, float, float, float, float, float, float, str]:
    """Drill the published synthetic lateral with three strategies and score them against the true layer.

    The strategies are ``hold`` (keep 90 degrees), ``regional_plan`` (steer to
    a plane fitted to three offset wells) and ``guided`` (steer to the layer
    centre observed by GR). ``seed`` sets the GR noise. ``scenario_json`` is a
    JSON object that overrides fields of the published scenario, such as
    ``{"disturbance_height_ft": -20, "thickness_ft": 16}``. Empty, it stands
    for the published case.

    The answers are rows of eleven fields, and field 0 names their kind.

    - ``("step", strategy, step, MD, x, TVD, top, base, GR, inclination, action)``
    - ``("score", strategy, 0, percent in zone, mean distance from centre, maximum overshoot, maximum DLS, 0, 0, 0, name)``
    """
    _check("seed", seed, 0, 2**31 - 1)
    if len(scenario_json) > 4000:
        raise ValueError("scenario_json is longer than 4,000 characters. Pass only the fields to change.")
    async for row in _from_thread(_case_rows(seed, scenario_json)):
        yield row


def _study_rows(split: str) -> Iterator[tuple]:
    import numpy as np

    import geosteer as g

    scores: dict[str, list[float]] = {s: [] for s in g.STRATEGIES}
    for number, (case, seed, strategy, percent) in enumerate(g.study_trials(split), 1):
        scores[strategy].append(percent)
        yield "trial", number, case, seed, strategy, percent
    for strategy, values in scores.items():
        for label, value in (("mean", np.mean(values)), ("min", np.min(values)), ("max", np.max(values))):
            yield label, len(values), "all", 0, strategy, float(value)


@workflow.output_stream
async def robustness_study(split: str = "evaluation") -> WorkflowStreamOutput[str, int, str, int, str, float]:
    """Repeat the frozen robustness study of the original on held-out geologies and sensors.

    ``split`` is ``evaluation`` (8 held-out cases with 5 noise seeds, the
    default), ``development`` (the 2 cases that shaped the controller, with 2
    seeds) or ``random`` (30 random cases drawn for this workflow, with 3
    seeds). The answers are ``("trial", number, case, seed, strategy, percent
    in zone)`` and, at the end, ``(statistic, trials, "all", 0, strategy,
    value)`` with the mean, the minimum and the maximum of each strategy.
    """
    if split not in {"evaluation", "development", "random"}:
        raise ValueError(f"split must be 'evaluation', 'development' or 'random', not {split!r}.")
    async for row in _from_thread(_study_rows(split)):
        yield row


def _well_rows(las: bytes, survey_csv: str, settings: dict) -> Iterator[tuple]:
    import geosteer as g

    if not las and not survey_csv.strip():
        las, survey_csv = g.example_well()
    elif not las or not survey_csv.strip():
        raise ValueError("Pass both the LAS file and the survey CSV, or neither for the bundled example well.")
    for d in g.steer_well(las, survey_csv, **settings):
        calibrated = d.status == "calibrated"
        yield (d.md_ft, d.x_ft, d.tvd_ft, d.inc_deg, d.median_gr_api,
               d.distance_below_center_ft if calibrated else NULL, d.center_tvd_ft if calibrated else NULL,
               d.status, d.action, d.target_inc_deg)


@workflow.output_stream
async def steer_well(
    las: bytes = b"",
    survey_csv: str = "",
    gr_curve: str = "",
    gr_center: float = 80.0,
    gr_gradient: float = 2.0,
    gr_min: float = 22.0,
    gr_max: float = 158.0,
    start_md_ft: float = 2000.0,
    step_ft: float = 50.0,
    window_ft: float = 20.0,
    section_azimuth_deg: float = 90.0,
    tie_in_tvd_ft: float = 0.0,
    log_data: WorkflowData = None,
    survey_data: WorkflowData = None,
) -> WorkflowStreamOutput[float, float, float, float, float, float, float, str, str, float]:
    """Replay GR-based steering advice along one recorded well.

    ``las`` is a LAS 2.0 file with a depth curve in feet or metres and a GR
    curve, named in ``gr_curve`` or found among GR, GAMMA, GRC and similar.
    ``survey_csv`` is a CSV text with the columns md_ft, inc_deg and azi_deg,
    from the first station at TVD ``tie_in_tvd_ft``. Both empty, they stand for
    the bundled synthetic well of the published scenario. A GR of
    ``gr_center`` marks the layer centre, and ``gr_gradient`` API units make
    one foot. Readings outside ``gr_min`` and ``gr_max`` count as saturated.

    The answers are ``(MD, section x, TVD, inclination, median GR, distance
    below centre, centre TVD, status, action, target inclination)``, one row
    per decision point. Saturated rows have -999.25 for the distance and the
    centre, because a clipped GR gives only a direction.

    ``log_data`` is a well log from PERD's file manager, in the JSON Well Log Format, and takes the place of ``las``.

    ``survey_data`` is a list of records with the same columns from the file manager and takes the place of ``survey_csv``.
    """
    survey_csv = await asyncio.to_thread(table_of, survey_csv, survey_data)
    las = await asyncio.to_thread(las_of, las, log_data)
    _check("gr_center", gr_center, -1000, 10000)
    _check("gr_gradient", gr_gradient, 1e-6, 1000)
    _check("gr_min", gr_min, -1000, 10000)
    _check("gr_max", gr_max, -1000, 10000)
    _check("start_md_ft", start_md_ft, 0, 100000)
    _check("step_ft", step_ft, 1, 1000)
    _check("window_ft", window_ft, 0.5, 1000)
    _check("section_azimuth_deg", section_azimuth_deg, 0, 359.999)
    _check("tie_in_tvd_ft", tie_in_tvd_ft, -10000, 100000)
    if len(las) > 50 * 2**20:
        raise ValueError("The LAS file is larger than 50 MB. Export only the depth and GR curves.")
    settings = dict(gr_curve=gr_curve, gr_center=gr_center, gr_gradient=gr_gradient, gr_min=gr_min, gr_max=gr_max,
                    start_md_ft=start_md_ft, step_ft=step_ft, window_ft=window_ft,
                    section_azimuth_deg=section_azimuth_deg, tie_in_tvd_ft=tie_in_tvd_ft)
    async for row in _from_thread(_well_rows(las, survey_csv, settings)):
        yield row


@workflow.unary
def score_plan(survey_csv: str, scenario_json: str = "") -> str:
    """Score a planned or drilled survey against the true layer of the synthetic scenario.

    ``survey_csv`` has the columns md_ft, inc_deg and azi_deg from MD 0, and
    it must reach the end of the lateral, MD 7,000 ft in the published case.
    ``scenario_json`` overrides fields of the scenario as in ``case_study``.
    The answer is a JSON object with the percent of the lateral in the layer,
    the mean distance from its centre, the maximum overshoot and the maximum
    dogleg severity.
    """
    import geosteer as g

    scenario = g.scenario_from_json(scenario_json)
    md, inc, azi = g.read_survey(survey_csv)
    if md[0] != 0:
        raise ValueError("The survey must start at MD 0, the tie-in of the synthetic scenario.")
    t = g.minimum_curvature(md, inc, azi)
    stations = [g.station_of(t, i) for i in range(len(md))]
    if md[-1] < scenario.max_md_ft - 1e-8:
        raise ValueError(f"The survey ends at MD {md[-1]:.0f} ft. Extend it to {scenario.max_md_ft:.0f} ft.")
    return json.dumps({key: round(value, 4) for key, value in g.evaluate(stations, scenario).items()})


@workflow.bi_di
async def advise(
    readings: WorkflowStreamInput[float, float, float, float],
    gr_center: float = 80.0,
    gr_gradient: float = 2.0,
    gr_min: float = 22.0,
    gr_max: float = 158.0,
    tie_in_tvd_ft: float = 0.0,
) -> WorkflowStreamOutput[float, float, float, str, float]:
    """Answer a live stream of survey stations and GR readings with steering advice.

    The readings are ``(MD, inclination, azimuth, GR)`` in increasing MD, with
    the first station at TVD ``tie_in_tvd_ft``. The answers are ``(MD, TVD,
    centre TVD, action, target inclination)``, one per reading. A saturated
    GR gives a centre of -999.25 and a direction only.
    """
    import geosteer as g

    _check("gr_gradient", gr_gradient, 1e-6, 1000)
    if not gr_max > gr_min:
        raise ValueError("gr_max must exceed gr_min.")
    station: dict | None = None
    history: list[dict] = []
    async for md, inc, azi, gr in readings:
        if station is None:
            t = g.minimum_curvature([md], [inc], [azi], tvd0=tie_in_tvd_ft)
            station = g.station_of(t, 0)
        else:
            if md <= station["md_ft"]:
                raise ValueError(f"MD must increase from reading to reading, and {md} follows {station['md_ft']}.")
            t = g.minimum_curvature([station["md_ft"], md], [station["inc_deg"], inc], [station["azi_deg"], azi])
            station = {**g.station_of(t, 1), "tvd_ft": station["tvd_ft"] + float(t["tvd"][1]),
                       "north_ft": station["north_ft"] + float(t["north"][1]),
                       "east_ft": station["east_ft"] + float(t["east"][1])}
            station["x_ft"] = station["east_ft"]
        if gr_min < gr < gr_max:
            history.append({"x_ft": station["x_ft"], "tvd_ft": station["tvd_ft"], "GR": gr})
            action, target = g.guided_command(station, history, gr_center, gr_gradient)
            center = g.observed_center_tvd(station["tvd_ft"], gr, gr_center, gr_gradient)
        else:
            action = "DROP" if gr <= gr_min else "BUILD"
            target, center = inc + (-1.0 if action == "DROP" else 1.0), NULL
        yield station["md_ft"], station["tvd_ft"], center, action, float(target)
