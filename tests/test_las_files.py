"""A log of the user's reaches the operations as the LAS file that they read."""

import io
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from perd_worker import WorkflowData

from las_files import las_bytes, las_of, log_document

ROOT = Path(__file__).resolve().parents[1]
LAS = b"""~VERSION INFORMATION
 VERS. 2.0 : CWLS LOG ASCII STANDARD
 WRAP. NO  : ONE LINE PER DEPTH STEP
~WELL INFORMATION
 STRT.M 100.0 :
 STOP.M 101.0 :
 STEP.M 0.5 :
 NULL. -999.25 :
 WELL. A-7 : WELL
 KB.M 25.5 : KELLY BUSHING
~CURVE INFORMATION
 DEPT.M : DEPTH
 GR.GAPI : GAMMA RAY
~A
 100.0 55.25
 100.5 -999.25
 101.0 61.5
"""


def test_a_log_survives_the_way_through_the_file_manager():
    import lasio

    document = log_document(LAS)
    assert document[0]["header"]["well"] == "A-7" and document[0]["data"][1] == [100.5, None]
    assert [c["unit"] for c in document[0]["curves"]] == ["M", "GAPI"]
    data = WorkflowData.from_bytes(json.dumps(document).encode(), name="a7.json")
    las = lasio.read(io.StringIO(las_bytes(data).decode()))
    assert las.well["WELL"].value == "A-7" and float(las.well["KB"].value) == 25.5
    assert las.curves["GR"].unit == "GAPI" and las.curves[0].unit == "M"
    np.testing.assert_allclose(las["GR"], [55.25, np.nan, 61.5])
    np.testing.assert_allclose(las.index, [100.0, 100.5, 101.0])
    assert las_of(b"typed", None) == b"typed" and las_of(b"", data) == las_bytes(data)


@pytest.mark.parametrize(
    ("content", "problem"),
    [
        ([{"depth": 1.0, "gr": 2.0}], "no well log in the JSON Well Log Format"),
        ([{"curves": [{"name": "DEPT"}], "data": [[1]]}], "at least one log curve"),
        ([{"curves": [{"name": "DEPT"}, {"name": "GR"}], "data": [[1, 2], [3]]}], "Row 2"),
        ([{"curves": [{"name": "DEPT"}, {"name": "GR"}], "data": []}], "holds no rows"),
        ([{"curves": [{"name": "DEPT"}, {"name": "GR"}], "data": [[1, "x"]]}], "no number"),
    ],
)
def test_a_file_that_is_no_log_is_named_with_its_problem(content, problem):
    data = WorkflowData.from_bytes(json.dumps(content).encode(), name="mine.json")
    with pytest.raises(ValueError, match=problem):
        las_bytes(data)


def test_the_script_converts_a_las_file(tmp_path):
    (tmp_path / "a7.las").write_bytes(LAS)
    subprocess.run([sys.executable, str(ROOT / "tools/to_json.py"), str(tmp_path / "a7.las")], check=True, capture_output=True)
    assert json.loads((tmp_path / "a7.json").read_text()) == log_document(LAS)
