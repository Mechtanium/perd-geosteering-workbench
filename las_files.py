"""Well logs from PERD's file manager.

The file manager keeps files as JSON, so a log is stored there in the JSON Well Log Format (https://jsonwelllogformat.org), one object with a ``header``, the ``curves`` with their units, and the ``data`` with one row per depth. The readers of this workflow take LAS 2.0, so :func:`las_bytes` writes a LAS file from it. ``tools/to_json.py`` makes the JSON from a LAS file. The items of the LAS well section travel in the header under ``las``, since the workflow reads coordinates and elevations there.
"""

from __future__ import annotations

import io
import math
from typing import Any

NULL = -999.25
HINT = "tools/to_json.py in this workflow's repository makes such a file from a LAS file."
#: Items that a LAS writer derives from the data.
DERIVED = ("STRT", "STOP", "STEP", "NULL")


def log_document(content: bytes) -> list[dict]:
    """A LAS file as a JSON Well Log Format document with one log."""
    import lasio

    las = lasio.read(io.StringIO(content.decode("utf-8", errors="replace")), ignore_header_errors=True)
    items = {i.mnemonic: {"unit": str(i.unit or ""), "value": _plain(i.value), "description": str(i.descr or "")}
             for i in las.well if i.mnemonic not in DERIVED}
    columns = [[_plain(v) for v in curve.data] for curve in las.curves]
    rows = [list(row) for row in zip(*columns)]
    depths = [row[0] for row in rows if row[0] is not None]
    name = str(items.get("WELL", {}).get("value") or "")
    return [{
        "header": {"name": name, "well": name, "startIndex": depths[0] if depths else None, "endIndex": depths[-1] if depths else None, "las": items},
        "curves": [{"name": c.mnemonic, "description": str(c.descr or ""), "quantity": None, "unit": str(c.unit or ""), "valueType": "float", "dimensions": 1} for c in las.curves],
        "data": rows,
    }]


def _plain(value: Any) -> Any:
    """A LAS value as JSON takes it, with ``None`` for a gap."""
    if isinstance(value, str):
        return value
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value) if value is not None else None
    if not math.isfinite(number):
        return None
    return int(number) if number.is_integer() and abs(number) < 1e15 else number


def las_bytes(data: Any) -> bytes:
    """The LAS 2.0 file of the log behind a ``WorkflowData``. A ``ValueError`` names the first problem of the file."""
    import lasio
    import numpy as np

    document = data.json()
    log = document[0] if isinstance(document, list) and document else document
    if not isinstance(log, dict) or not isinstance(log.get("curves"), list) or not isinstance(log.get("data"), list):
        raise ValueError(f"{data.name} is no well log in the JSON Well Log Format, with curves and data. {HINT}")
    curves, rows = log["curves"], log["data"]
    names = [str(c.get("name", "")) if isinstance(c, dict) else "" for c in curves]
    if len(names) < 2 or not all(names):
        raise ValueError(f"{data.name} needs a depth curve and at least one log curve, all of them with a name.")
    wrong = next((n for n, row in enumerate(rows, 1) if not isinstance(row, list) or len(row) != len(names)), None)
    if wrong is not None or not rows:
        raise ValueError(f"{data.name} holds no rows." if not rows else f"Row {wrong} of {data.name} does not have one value per curve.")
    try:
        table = np.array([[math.nan if v is None else float(v) for v in row] for row in rows])
    except (TypeError, ValueError):
        raise ValueError(f"{data.name} holds a value that is no number.") from None
    las = lasio.LASFile()
    las.well["NULL"].value = NULL
    header = log.get("header") if isinstance(log.get("header"), dict) else {}
    items = header.get("las") if isinstance(header.get("las"), dict) else {}
    well = header.get("well") or header.get("name") or data.name
    for key, item in {"WELL": {"value": well}, **items}.items():
        if key not in DERIVED and isinstance(item, dict):
            las.well[key] = lasio.HeaderItem(key, unit=str(item.get("unit") or ""), value=item.get("value") if item.get("value") is not None else "", descr=str(item.get("description") or ""))
    for index, (name, curve) in enumerate(zip(names, curves)):
        las.append_curve(name, table[:, index], unit=str(curve.get("unit") or ""), descr=str(curve.get("description") or ""))
    out = io.StringIO()
    las.write(out, version=2.0, fmt="%.10g")
    return out.getvalue().encode()


def las_of(las_file: bytes, data: Any) -> bytes:
    """The LAS file of a call: that of the user's log if one came with it, else ``las_file``."""
    return las_file if data is None else las_bytes(data)
