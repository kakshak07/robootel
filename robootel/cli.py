"""Command-line tools for file-based telemetry integration."""

import argparse
import json
from pathlib import Path
import sys
from time import time_ns

from . import __version__, decode_logs, encode_logs, incident_report, load_registry, normalize_capture


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    normalize = commands.add_parser("normalize", help="map ROS 2 or VDA 5050 capture envelopes to OTLP JSON")
    normalize.add_argument("files", type=Path, nargs="+")
    normalize.add_argument("--base-ns", type=int, help="Unix nanosecond anchor for fixture offsets")
    normalize.add_argument("--service-name", default="robootel-replay")
    report = commands.add_parser("report", help="query common events from one or more OTLP JSON files")
    report.add_argument("files", type=Path, nargs="+")
    commands.add_parser("registry", help="print the experimental event contract")
    args = parser.parse_args()
    try:
        if args.command == "registry":
            result = load_registry()
        else:
            documents = [json.loads(path.read_text(encoding="utf-8")) for path in args.files]
            if args.command == "normalize":
                anchor = args.base_ns if args.base_ns is not None else time_ns()
                events = [event for document in documents for event in normalize_capture(document, anchor)]
                result = encode_logs(events, service_name=args.service_name)
            else:
                result = incident_report(event for document in documents for event in decode_logs(document))
    except (KeyError, TypeError, ValueError, OSError) as error:
        print(f"robootel: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0
