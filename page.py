"""The page of the Geosteering Workbench workflow, with the inputs on the left.

The Case study tab runs ``case_study`` and compares guided steering with two
simple benchmarks. The Held-out study tab runs ``robustness_study``. The
Uploaded well tab runs ``steer_well`` on the bundled example or on a log file
and a survey of the viewer.
"""

import csv
import io
import json

import perdlit as pl

import geosteer as g
from workflow import NULL, case_study, robustness_study, steer_well


def run_line(run: pl.Run, idle: str) -> None:
    """The state of a run in words."""
    if run.state == "running":
        pl.caption("Running. The charts fill in as the answers arrive.")
    elif run.state == "error":
        pl.markdown(f"**The run failed.** `{run.error}`")
    elif run.state == "done" and run.started_at and run.finished_at:
        pl.caption(f"Finished in {run.finished_at - run.started_at:.1f} s.")
    elif run.state == "detached":
        pl.caption("The page restarted during this run. Run it again for its results.")
    else:
        pl.caption(idle)


def rows_of(run: pl.Run, kind: str) -> list:
    return [row for row in run.outputs if isinstance(row, (list, tuple)) and row[0] == kind]


def advice_csv(run: pl.Run) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["md_ft", "section_x_ft", "tvd_ft", "inc_deg", "median_gr_api", "distance_below_center_ft",
                     "center_tvd_ft", "status", "action", "target_inc_deg"])
    writer.writerows(run.outputs)
    return out.getvalue().encode()


# --------------------------------------------------------------------- sidebar
with pl.sidebar:
    pl.header("Synthetic scenario")
    seed = pl.number_input("Noise seed", 0, 2**31 - 1, 123, 1, key="seed", help="The published case uses seed 123.")
    height = pl.number_input("Disturbance height (ft)", -80.0, 80.0, 25.0, 1.0, key="height",
                             help="The step of the layer centre near x = 2,800 ft. Positive values go deeper.")
    width = pl.number_input("Disturbance width (ft)", 20.0, 2000.0, 300.0, 10.0, key="width")
    thickness = pl.number_input("Layer thickness (ft)", 4.0, 100.0, 24.0, 1.0, key="thickness")
    dip = pl.number_input("Regional dip (ft per ft)", -0.05, 0.05, 0.005, 0.001, key="dip",
                          help="Positive values deepen eastwards.")
    split = pl.selectbox("Held-out split", ["evaluation", "random", "development"], key="split",
                         help="evaluation is the frozen held-out set of the original study.")

    pl.header("Recorded well")
    source = pl.radio("Source", ["Bundled example", "My files"], key="source")
    log, survey, problem = None, None, None
    if source != "Bundled example":
        log = pl.get_data("Well log", type="json", key="log",
                          help="A log with a depth curve and a GR curve in the JSON Well Log Format. "
                               "tools/to_json.py in the workflow's repository makes one from a LAS file.")
        survey = pl.get_data("Survey", type="json", key="survey",
                             help="A list of records with the fields md_ft, inc_deg and azi_deg, from MD 0 or the tie-in. "
                                  "tools/to_json.py makes one from a CSV file.")
        if log is None or survey is None:
            problem = "Choose both files to begin."
    gr_curve = pl.text_input("GR curve name", "", key="gr_curve", placeholder="found automatically")
    gr_center = pl.number_input("GR at the layer centre (API)", 0.0, 500.0, 80.0, 1.0, key="gr_center")
    gr_gradient = pl.number_input("GR gradient (API per ft)", 0.01, 100.0, 2.0, 0.1, key="gr_gradient",
                                  help="The rise of GR per foot below the layer centre.")
    gr_min = pl.number_input("Lowest usable GR (API)", 0.0, 500.0, 22.0, 1.0, key="gr_min")
    gr_max = pl.number_input("Highest usable GR (API)", 0.0, 1000.0, 158.0, 1.0, key="gr_max")
    start_md = pl.number_input("First MD (ft)", 0.0, 100000.0, 2000.0, 50.0, key="start_md")
    step = pl.number_input("Decision interval (ft)", 1.0, 1000.0, 50.0, 5.0, key="step")
    tie_in = pl.number_input("TVD of the first survey station (ft)", -10000.0, 100000.0, 0.0, 10.0, key="tie_in")

overrides = {"disturbance_height_ft": height, "disturbance_width_ft": width, "thickness_ft": thickness,
             "regional_dip": dip}
changed = {k: v for k, v in overrides.items() if v != getattr(g.Scenario(), k)}

# ------------------------------------------------------------------------ page
pl.title("Geosteering Workbench")
pl.markdown(
    "Steering of a 5,000 ft horizontal lateral through a 24 ft target layer whose depth changes along the well. "
    "A gamma-ray (GR) sensor near the bit reveals the distance from the layer centre, and a feedback rule turns it "
    "into BUILD, HOLD or DROP commands within a dogleg limit of 3 degrees per 100 ft. All geology here is synthetic."
)
case_tab, study_tab, well_tab = pl.tabs(["Case study", "Held-out study", "Uploaded well"], key="tabs")

with case_tab:
    run = pl.button("Drill the three strategies", callable=case_study,
                    kwargs={"seed": seed, "scenario_json": json.dumps(changed) if changed else ""}, key="case")
    run_line(run, "A run takes under a second. The defaults reproduce the published case.")
    a, b, c = pl.columns(3)
    for column, strategy in zip((a, b, c), ("guided", "regional_plan", "hold")):
        column.metric(f"{g.STRATEGY_NAMES[strategy]} in zone (%)", run, field=3, fmt=".1f",
                      where=[(0, "score"), (1, strategy)])
    pl.caption(
        "The published case reports 38.1 % in zone for holding 90 degrees and 97.2 % for guided steering, with seed 123. "
        "The offset-derived plan is a second benchmark that steers to a plane fitted to three offset wells. "
        "The case study shaped the guided rule, so the Held-out study tab gives the fairer comparison."
    )
    pl.subheader("Guided steering")
    pl.line_chart(run, x=4, y=[6, 5, 7], where=[(0, "step"), (1, "guided")],
                  labels=["Horizontal position x (ft)", "TVD (ft)"], legend=["Top", "Bit", "Base"], key="guided")
    pl.subheader("Hold inclination")
    pl.line_chart(run, x=4, y=[6, 5, 7], where=[(0, "step"), (1, "hold")],
                  labels=["Horizontal position x (ft)", "TVD (ft)"], legend=["Top", "Bit", "Base"], key="hold")
    pl.subheader("GR seen by the guided bit")
    pl.line_chart(run, x=4, y=8, where=[(0, "step"), (1, "guided")], labels=["x (ft)", "GR (API)"], key="gr")
    pl.feed(run, fields=[10, 3, 4, 5, 6], where=(0, "score"),
            labels=["Strategy", "In zone (%)", "Mean distance from centre (ft)", "Maximum overshoot (ft)",
                    "Maximum DLS (deg/100 ft)"], height=160, key="scores", empty="The scores appear after the run.")
    pl.caption("TVD grows downwards, so the chart shows depth as a rising number.")

with study_tab:
    pl.markdown(
        "The original study froze 8 evaluation cases with changed dip, thickness and disturbance, and imperfect GR "
        "sensors with bias, wrong gradient, missing or late readings and clipping, before it ran them. The random "
        "split adds 30 cases drawn for this workflow."
    )
    study = pl.button("Run the study", callable=robustness_study, kwargs={"split": split}, key="study")
    totals = {"evaluation": 120, "random": 270, "development": 12}
    run_line(study, "The evaluation split takes about 2 seconds, the random split about 5.")
    pl.progress(study, total=totals[split], field=1, where=(0, "trial"))
    a, b, c = pl.columns(3)
    for column, strategy in zip((a, b, c), ("guided", "regional_plan", "hold")):
        column.metric(f"{g.STRATEGY_NAMES[strategy]}, mean (%)", study, field=5, fmt=".1f",
                      where=[(0, "mean"), (4, strategy)])
    pl.caption(
        "Published means on the evaluation split are 85.83 % guided, 39.29 % offset-derived plan and 28.34 % hold. "
        "Guided steering fails in the saturation case, where clipped GR hides the layer, and ties the plan there."
    )
    pl.feed(study, fields=[2, 3, 4, 5], where=(0, "trial"),
            labels=["Case", "Seed", "Strategy", "In zone (%)"], height=300, key="trials")
    pl.feed(study, fields=[0, 4, 5, 1], where=[(2, "all")], labels=["Statistic", "Strategy", "In zone (%)", "Trials"],
            height=240, key="summary", empty="The summary appears after the last trial.")

with well_tab:
    pl.markdown(
        "A replay of steering advice along a recorded well. The GR of the last 20 ft before a decision point gives "
        "the distance from the layer centre under the calibration in the sidebar. The advice does not change the "
        "recorded path. The bundled example is the synthetic well of the published case, drilled at 90 degrees."
    )
    if problem:
        pl.caption(problem)
    advice = pl.button(
        "Replay the advice", callable=steer_well,
        kwargs={**({"log_data": log, "survey_data": survey} if log and survey else {}), "gr_curve": gr_curve, "gr_center": gr_center,
                "gr_gradient": gr_gradient, "gr_min": gr_min, "gr_max": gr_max, "start_md_ft": start_md,
                "step_ft": step, "tie_in_tvd_ft": tie_in},
        key="well", disabled=problem is not None)
    run_line(advice, "A replay takes under a second for a well of 7,000 ft.")
    a, b = pl.columns(2)
    a.metric("Last action", advice, field=8)
    b.metric("Last distance below centre (ft)", advice, field=5, fmt=".1f", where=(7, "calibrated"))
    pl.line_chart(advice, x=1, y=[2, 6], where=(7, "calibrated"), labels=["Section x (ft)", "TVD (ft)"],
                  legend=["Well", "Interpreted centre"], key="well_chart")
    pl.feed(advice, fields=[0, 4, 5, 7, 8, 9],
            labels=["MD (ft)", "Median GR (API)", "Below centre (ft)", "Status", "Action", "Target inc (deg)"],
            height=300, key="advice")
    pl.caption(f"Saturated rows carry {NULL} for the distance and the centre, since clipped GR shows only a direction.")
    if advice.state == "done" and advice.outputs:
        pl.download("Download the advice", lambda: advice_csv(advice), filename="advice.csv", mime="text/csv",
                    key="advice_csv")
    pl.caption("Example well credited to the GeoSteering Workbench of Tanner Eischen, MIT licence, synthetic data.")
