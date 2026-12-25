"""Turn a well log or a table into the JSON that PERD's file manager takes.

    python tools/to_json.py well.las             # writes well.json
    python tools/to_json.py survey.csv data.json

A LAS file becomes a document in the JSON Well Log Format and needs the package ``lasio``. A CSV file becomes a list of records with the names of its columns.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from las_files import log_document  # noqa: E402
from user_files import json_text, records_of  # noqa: E402


def main(arguments: list[str]) -> None:
    if not 1 <= len(arguments) <= 2:
        raise SystemExit(__doc__)
    source = Path(arguments[0])
    target = Path(arguments[1]) if len(arguments) > 1 else source.with_suffix(".json")
    if target.resolve() == source.resolve():
        raise SystemExit("The result needs another name than the source.")
    if source.suffix.lower() == ".las":
        document = log_document(source.read_bytes())
        target.write_text(json.dumps(document, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        print(f"{target}: {len(document[0]['data']):,} depths of {', '.join(c['name'] for c in document[0]['curves'])}")
        return
    try:
        records = records_of(source.read_text(encoding="utf-8-sig", errors="replace"))
    except ValueError as error:
        raise SystemExit(f"{source}: {error}") from None
    target.write_text(json_text(records), encoding="utf-8")
    print(f"{target}: {len(records):,} records with the fields {', '.join(records[0]) if records else 'none'}")


if __name__ == "__main__":
    main(sys.argv[1:])
