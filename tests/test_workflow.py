"""Tests of the operations, called as the worker calls them."""

import asyncio
import json

import pytest
from perd_worker.compiler import compile_contract

import geosteer as g
import workflow


def collect(stream):
    async def run():
        return [item async for item in stream]

    return asyncio.run(run())


def typed(name, rows):
    types = workflow.workflow.ops[name].output_item_types
    return all(tuple(type(v) for v in row) == types for row in rows)


def test_the_operations_compile_as_on_perd():
    assert compile_contract("geosteering_workbench", workflow.workflow) is not None
    assert sorted(workflow.workflow.ops) == ["advise", "case_study", "robustness_study", "score_plan", "steer_well"]


def test_case_study_streams_steps_and_scores():
    rows = collect(workflow.case_study())
    assert typed("case_study", rows)
    scores = {row[1]: row[3] for row in rows if row[0] == "score"}
    assert scores["hold"] == pytest.approx(38.0716, abs=1e-4)
    assert scores["guided"] == pytest.approx(97.1743, abs=1e-4)
    assert sum(1 for row in rows if row[0] == "step" and row[1] == "guided") == 100


def test_case_study_takes_scenario_changes():
    rows = collect(workflow.case_study(scenario_json='{"disturbance_height_ft": 0, "regional_dip": 0}'))
    scores = {row[1]: row[3] for row in rows if row[0] == "score"}
    assert scores["hold"] == pytest.approx(100.0)


def test_robustness_study_streams_trials_and_summary():
    rows = collect(workflow.robustness_study("development"))
    assert typed("robustness_study", rows)
    assert [row[1] for row in rows if row[0] == "trial"] == list(range(1, 13))
    means = {row[4]: row[5] for row in rows if row[0] == "mean"}
    assert means["hold"] == pytest.approx((38.07162079659706 + 100) / 2)


def test_steer_well_uses_the_example_without_files():
    rows = collect(workflow.steer_well())
    assert typed("steer_well", rows) and len(rows) == 100
    assert {row[7] for row in rows} == {"calibrated", "saturated"}
    assert all(row[6] == workflow.NULL for row in rows if row[7] == "saturated")


def test_steer_well_reads_an_uploaded_well_in_metres():
    las, survey = g.example_well()
    metric = las.replace(b"STRT.FT", b"STRT.M ").replace(b"DEPT.FT", b"DEPT.M ")
    rows = collect(workflow.steer_well(las=metric, survey_csv=survey, start_md_ft=0.0, step_ft=500.0))
    # 7,000 m of log meet 7,000 ft of survey, so the overlap is the survey.
    assert rows and rows[-1][0] == pytest.approx(7000.0)


def test_score_plan_scores_the_held_path():
    survey = "md_ft,inc_deg,azi_deg\n" + "\n".join(
        f"{s['md_ft']},{s['inc_deg']},{s['azi_deg']}" for s in g.landing_stations(g.Scenario())
    ) + "\n7000,90,90\n"
    result = json.loads(workflow.score_plan(survey))
    assert result["percent_in_zone"] == pytest.approx(38.0716, abs=1e-3)


def test_advise_answers_each_reading():
    async def readings():
        for md, gr in ((2000.0, 80.0), (2050.0, 90.0), (2100.0, 100.0), (2150.0, 10.0)):
            yield md, 90.0, 90.0, gr

    async def run():
        return [row async for row in workflow.advise(readings(), tie_in_tvd_ft=1455.0)]

    rows = asyncio.run(run())
    assert typed("advise", rows) and len(rows) == 4
    assert rows[1][2] == pytest.approx(1450.0) and rows[1][3] == "BUILD"
    assert rows[3][2] == workflow.NULL and rows[3][3] == "DROP"


@pytest.mark.parametrize(
    "call, message",
    [
        (lambda: collect(workflow.case_study(seed=-1)), "seed"),
        (lambda: collect(workflow.case_study(scenario_json="[1]")), "JSON object"),
        (lambda: collect(workflow.robustness_study("test")), "split"),
        (lambda: collect(workflow.steer_well(las=b"x")), "both"),
        (lambda: collect(workflow.steer_well(step_ft=0)), "step_ft"),
        (lambda: workflow.score_plan("md_ft,inc_deg,azi_deg\n0,0,90\n100,0,90"), "Extend"),
    ],
)
def test_bad_arguments_are_refused(call, message):
    with pytest.raises(ValueError, match=message):
        call()
