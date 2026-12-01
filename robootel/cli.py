"""Command-line tools for file-based telemetry integration."""

import argparse
import json
from pathlib import Path
import sys

from . import __version__, decode_logs, encode_logs, incident_report, load_registry, normalize_capture
from .demo import demo_report
from .model import PRODUCER


def read_events(paths, parse):
    for path in paths:
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            yield from parse(document)
        except (KeyError, TypeError, ValueError, OSError) as error:
            raise ValueError(f"{path}: {error}") from error


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    normalize = commands.add_parser("normalize", help="map ROS 2 or VDA 5050 capture envelopes to OTLP JSON")
    normalize.add_argument("files", type=Path, nargs="+")
    normalize.add_argument("--base-ns", type=int, help="explicit Unix nanosecond anchor for legacy captures")
    normalize.add_argument("--service-name", default="robootel-replay")
    report = commands.add_parser("report", help="query common events from one or more OTLP JSON files")
    report.add_argument("files", type=Path, nargs="+")
    report.add_argument("--timeline", action="store_true", help="include events ordered by occurrence time")
    demo = commands.add_parser("demo", help="run the built-in synthetic incident")
    demo.add_argument("--format", choices=["text", "json"], default="text")
    commands.add_parser("registry", help="print the experimental event contract")
    args = parser.parse_args()
    try:
        if args.command == "registry":
            result = load_registry()
        elif args.command == "demo":
            result = demo_report()
            if args.format == "text":
                before = result["before_delayed_delivery"]["missions"][0]["primary_fault"]
                after = result["after_delayed_delivery"]["missions"][0]["primary_fault"]
                print(f"Synthetic mission timed out. Primary fault before delivery: {before['status']}.")
                print(f"After delivery: {after['status']} ({after['component']}/{after['code']}).")
                return 0
        elif args.command == "normalize":
            events = read_events(args.files, lambda capture: normalize_capture(capture, args.base_ns))
            result = encode_logs(events, service_name=args.service_name)
        else:
            result = incident_report(read_events(args.files, decode_logs), include_timeline=args.timeline)
    except (KeyError, TypeError, ValueError, OSError) as error:
        print(f"robootel: {error}", file=sys.stderr)
        if args.command == "report" and str(error).endswith(f"Missing {PRODUCER}"):
            print("For the bundled v0.1 OTLP examples, run python3 verify_examples.py. "
                  "Other legacy data needs a verified producer identity before import.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0
