# Changelog

## 0.2.1

- The summary names the user's own well log in place of an uploaded LAS well, since the page takes logs in the JSON Well Log Format.

## 0.2.0

- The page takes the user's data from PERD's file manager with **Well log** and **Survey**, as JSON, in place of LAS and CSV uploads. `tools/to_json.py` makes such files.
- `steer_well` accepts the files as the new optional parameters `log_data` and `survey_data` and reads them from the file manager. Earlier parameters and all answers are unchanged.
- The workflow is built with perd-worker 0.10, so its worker and its page have read-only files, `/tmp` in memory and 50 MiB of scratch disk each.

## 0.1.0

- First version as a PERD workflow, ported from version 0.2.3 of the GeoSteering Workbench of Tanner Eischen.
- The synthetic geology, the GR sensor, the minimum-curvature calculation, the steering mechanics, the three strategies, the truth evaluator and the frozen robustness study now live in one numpy module, `geosteer.py`, without Streamlit, pandas or pydantic.
- The port reproduces the published case study (38.07 % and 97.17 % in zone) and the frozen held-out study (85.83 %, 39.29 % and 28.34 %) to nine decimals.
- A random split of 30 geologies, drawn for this workflow, adds a held-out check that the original author did not choose.
- A replay of GR-based steering advice on one uploaded LAS well, a scoring of planned surveys and a live advice stream are new operations.
- The project store, the run history, the uncertainty ensemble, the PDF report and the Streamlit pages of the original stay in the repository but are not part of the workflow.
