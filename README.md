# Geosteering Workbench

Synthetic geosteering of a horizontal well. A gamma-ray (GR) sensor near the bit reveals the distance of the well from the centre of a target layer, and a feedback rule turns that distance into BUILD, HOLD or DROP commands within a dogleg limit. A withheld geological model then scores the share of the lateral inside the layer. The workflow also replays steering advice along one well log of the user.

This workflow is a port of the [GeoSteering Workbench](https://github.com/Tanner-Eischen/GeoSteering) by Tanner Eischen, version 0.2.3, under the MIT licence. The original is a full Streamlit application with a project store, marker correlation, landing plans, run histories, an uncertainty ensemble and PDF reports. Its files stay in this repository, and its README is in `docs/UPSTREAM_README.md`.

## Method

The synthetic field has a target layer 24 ft thick. Its centre follows a regional dip of 5 ft per 1,000 ft and a smooth step of 25 ft over 300 ft near $x = 2{,}800$ ft. The well builds from a kickoff at 500 ft to 90 degrees at 2,000 ft MD and then drills a lateral of 5,000 ft in steps of 50 ft. A GR reading converts to a distance below the layer centre through a linear calibration

$$d = \frac{GR - GR_c}{g}$$

where:

- $d$ is the distance below the layer centre in feet,
- $GR$ is the measured gamma ray in API units,
- $GR_c = 80$ API is the gamma ray at the layer centre,
- $g = 2$ API per foot is the calibration gradient.

The guided rule fits the trend of the last six observed centres, adds the depth error divided by 150 ft, limits the slope to 0.08 and steers to the matching inclination. Steps follow the minimum-curvature method with a dogleg limit of 3 degrees per 100 ft and inclinations between 85 and 95 degrees. Two simple benchmarks share the same mechanics. Hold keeps 90 degrees, and the offset-derived plan steers to a plane fitted to marker picks in three offset wells.

## Operations

| Operation | Kind | Content |
| --- | --- | --- |
| `case_study` | output stream | The published lateral with the three strategies, step by step, and their scores. A JSON text can change the scenario. |
| `robustness_study` | output stream | The frozen held-out study of the original, or 30 random geologies, trial by trial. |
| `steer_well` | output stream | Advice at decision points along one LAS well and its survey, or along the bundled example well. |
| `score_plan` | unary | The share of a planned survey inside the synthetic layer, as JSON text. |
| `advise` | bidirectional stream | Advice for a live stream of survey stations and GR readings. |

The page runs the first three operations. All of them finish within a few seconds on the `small` class.

## A file of your own

On the page, choose **My files** and press **Well log** and **Survey**. The buttons offer the JSON files of PERD's file manager, and `steer_well` reads the chosen ones itself. A log is stored there in the [JSON Well Log Format](https://jsonwelllogformat.org), with a depth curve and a GR curve. `python tools/to_json.py well.las` turns a LAS 2.0 file into one. A survey is a list of records, such as `[{"md_ft": 0, "inc_deg": 0, "azi_deg": 90}, ...]`, and the same script makes one from a CSV file. In a call from Python, pass connected files as `log_data` and `survey_data`, or the bytes of a LAS file as `las` and CSV text as `survey_csv`.

## Results

| Check | Hold | Offset-derived plan | Guided |
| --- | --- | --- | --- |
| Published case, seed 123, as in the original README | 38.1 % | not published | 97.2 % |
| Published case, seed 123, this port | 38.07 % | 39.82 % | 97.17 % |
| Published case, seeds 1, 2 and 3 | 38.07 % | 39.82 % | 96.81 to 97.37 % |
| Frozen held-out study, 8 cases and 5 seeds, published | 28.34 % | 39.29 % | 85.83 % |
| Frozen held-out study, this port | 28.34 % | 39.29 % | 85.83 %, seed means 85.17 to 86.35 % |
| Random geologies, 30 cases and 3 seeds | 52.99 % | 62.43 % | 97.84 %, seed means 97.82 to 97.88 % |

The published case served the design of the guided rule, so its 97 % is an optimistic number. The held-out study of the original froze 8 cases with changed geology and imperfect sensors before it ran them. Guided steering beats hold in all 40 trials there and beats the offset-derived plan in 38. It ties the plan, about 37 % in zone, in the case with a clipped GR range, because clipped readings hide the layer and the rule then holds its course. The random split, drawn for this workflow from uniform ranges of dip, step height and width, step position, thickness and noise, gives guided steering a mean of 97.8 % and a worst trial of 90.2 %. The hold and plan benchmarks do not depend on the noise seed.

On the bundled example well, drilled at 90 degrees through the published field, the interpreted layer centre lies within 0.18 ft of the true centre on average and within 1.3 ft at worst, at the 41 decision points with unclipped GR.

## Limits

All geology here is synthetic, and the sensor is an idealised calibrated signal. Real gamma ray is far more ambiguous, with no unique link between a reading and a depth in the layer. The steering model is simple kinematics without a bottom-hole assembly, rig data or well control. The results show the behaviour of the method in a controlled model, not its value in a real well. The advice on an uploaded well rests entirely on the GR calibration given in the sidebar.

## Data

The data are synthetic and come from the code of the original repository. The example well in `examples/active_01` comes from its sample generator with seed 123 and a sampling step of 2 ft. The README in `data/volve` of the original describes Volve well logs, but the files themselves are not in the repository at the pinned commit, and this workflow does not use them.

## Running locally

```bash
pip install -r requirements.txt perd-worker[page] pytest
pytest tests
```

## Credits

The method, the synthetic scenario, the robustness study and the published numbers are the work of Tanner Eischen, copyright 2026, in [Tanner-Eischen/GeoSteering](https://github.com/Tanner-Eischen/GeoSteering) under the MIT licence in `LICENSE`.
