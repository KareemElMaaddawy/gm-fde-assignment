"""Load the source files into the database: `python -m receptionist.ingest [--reset]`.

Prints counts and ids, never names.
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from receptionist.data.load import LoadError, LoadReport, load
from receptionist.data.schema import open_engine
from receptionist.settings import get_rule_settings


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="receptionist.ingest", description=__doc__)
    parser.add_argument("--raw", type=Path, default=Path("data/raw"))
    parser.add_argument(
        "--reset", action="store_true", help="also delete bookings, events and handoffs"
    )
    args = parser.parse_args(argv)
    try:
        report = load(args.raw, open_engine(get_rule_settings().database), reset=args.reset)
    except LoadError as error:
        print(error, file=sys.stderr)
        return 1
    print(render(report))
    return 1 if report.errors else 0


def render(report: LoadReport) -> str:
    lines = [f"{table}: {count}" for table, count in report.counts.items()]
    lines += [f"parties, {role}: {count}" for role, count in report.parties_by_role.items()]
    lines.append(f"adverse parties found only in a summary: {report.adverse_from_summary}")
    for label, ids in [
        ("ERROR no area", report.no_area),
        ("ERROR no side", report.no_side),
        ("no topic", report.no_topic),
    ]:
        lines.append(f"{label}: {len(ids)} {' '.join(ids)}".rstrip())
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
