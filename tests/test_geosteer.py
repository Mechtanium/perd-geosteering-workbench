"""Tests of the method against the published numbers of the original."""

import math

import numpy as np
import pytest

import geosteer as g


def test_the_case_study_reproduces_the_published_numbers():
    # README of the original: 38.1 % for HOLD and 97.2 % for guided steering, seed 123.
    hold = g.run_case_study("hold").metrics["percent_in_zone"]
    guided = g.run_case_study("guided").metrics["percent_in_zone"]
    assert hold == pytest.approx(38.07162079659706, abs=1e-9)
    assert guided == pytest.approx(97.17426567844367, abs=1e-9)
    assert g.run_case_study("regional_plan").metrics["percent_in_zone"] == pytest.approx(39.82330760197963, abs=1e-9)


def test_the_guided_run_respects_the_dogleg_limit():
    run = g.run_case_study("guided")
    assert run.metrics["max_dls_deg_per_100ft"] <= 3.0 + 1e-9
    assert all(85.0 <= s["inc_deg"] <= 95.0 for s in run.stations[-len(run.steps):])
    assert run.stations[-1]["md_ft"] == pytest.approx(7000.0)


def test_the_held_out_study_reproduces_the_frozen_summary():
    # case_studies/robustness_v1/results/summary.json of the original.
    scores = {s: [] for s in g.STRATEGIES}
    for _, _, strategy, percent in g.study_trials("evaluation"):
        scores[strategy].append(percent)
    assert all(len(v) == 40 for v in scores.values())
    assert np.mean(scores["guided"]) == pytest.approx(85.8278322617184, abs=1e-9)
    assert np.mean(scores["regional_plan"]) == pytest.approx(39.285762892720236, abs=1e-9)
    assert np.mean(scores["hold"]) == pytest.approx(28.337712054069897, abs=1e-9)
    assert min(scores["guided"]) == pytest.approx(37.314382617096726, abs=1e-9)


def test_minimum_curvature_of_a_quarter_circle():
    md = np.linspace(0, 100 * math.pi / 2, 50)
    t = g.minimum_curvature(md, np.linspace(0, 90, 50), np.full(50, 90.0))
    assert t["tvd"][-1] == pytest.approx(100.0, rel=1e-9)
    assert t["east"][-1] == pytest.approx(100.0, rel=1e-9)
    assert t["dls"][1:] == pytest.approx(np.full(49, 9000 / (100 * math.pi / 2)), rel=1e-9)


def test_the_evaluator_counts_a_straight_line_inside_the_layer():
    scenario = g.Scenario(regional_dip=0.0, disturbance_height_ft=0.0)
    stations = [{"md_ft": m, "x_ft": m, "tvd_ft": scenario.landing_center_tvd_ft} for m in (0.0, 7000.0)]
    assert g.evaluate(stations, scenario)["percent_in_zone"] == pytest.approx(100.0)
    shifted = [{**s, "tvd_ft": s["tvd_ft"] + 13.0} for s in stations]
    assert g.evaluate(shifted, scenario)["percent_in_zone"] == pytest.approx(0.0)


def test_the_steering_replay_finds_the_true_centre_on_the_example_well():
    las, survey = g.example_well()
    decisions = list(g.steer_well(las, survey, start_md_ft=2000.0))
    scenario = g.Scenario()
    calibrated = [d for d in decisions if d.status == "calibrated"]
    errors = [abs(d.center_tvd_ft - float(np.mean(g.formation_top_base(d.x_ft, scenario)))) for d in calibrated]
    assert len(decisions) == 100 and len(calibrated) > 30
    assert np.mean(errors) < 0.5 and max(errors) < 2.0
    # The straight well rises above the deepening layer, so the saturated advice is DROP.
    assert all(d.action == "DROP" for d in decisions if d.status == "saturated")


@pytest.mark.parametrize(
    "call, message",
    [
        (lambda: g.run_case_study("zigzag"), "strategy"),
        (lambda: g.Scenario(thickness_ft=0), "thickness_ft"),
        (lambda: g.scenario_from_json('{"depth": 3}'), "Unknown scenario fields"),
        (lambda: g.read_survey("md_ft,inc\n0,0\n1,1"), "azi_deg"),
        (lambda: g.minimum_curvature([0, 0], [0, 0], [0, 0]), "increase"),
        (lambda: g.read_las(b""), "empty"),
        (lambda: list(g.steer_well(*g.example_well(), gr_curve="XYZ")), "no curve XYZ"),
    ],
)
def test_bad_inputs_are_refused(call, message):
    with pytest.raises(ValueError, match=message):
        call()
