"""Run the synthetic replay locally or through a Collector and VictoriaLogs."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

from robootel import HttpExporter

from .core import Event, REPLAY_ID, incident_report, normalize, replay_events, require


FIXTURES = Path(__file__).resolve().parent.parent / "examples" / "source"
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def load_stages(paths, base_ns=None, *, demo_base_ns=None):
    initial, delayed = [], []
    for path in paths:
        capture = json.loads(path.read_text(encoding="utf-8"))
        if demo_base_ns is not None:
            capture["base_time_ns"] = str(demo_base_ns)
        original = capture["records"]
        initial.extend(normalize({**capture, "records": [
            entry for entry in original if not entry.get("delayed", False)
        ]}, base_ns))
        delayed.extend(normalize({**capture, "records": [
            entry for entry in original if entry.get("delayed", False)
        ]}, base_ns))
    return initial, delayed


def request(url, data, content_type):
    try:
        with urlopen(Request(url, data=data, headers={"Content-Type": content_type}), timeout=5) as response:
            return response.read()
    except HTTPError as error:
        message = error.read(2048).decode("utf-8", errors="replace")
        raise ValueError(f"HTTP {error.code} from {url}: {message}") from error


def send(collector, events, replay_id):
    receipt = HttpExporter(f"{collector.rstrip('/')}/v1/logs").export(
        replay_events(events, replay_id), service_name="robotics-replay",
    )
    require(not receipt.rejected_records, f"Collector rejected records: {receipt}")
    if receipt.warning:
        print(f"Collector warning: {receipt.warning}", file=sys.stderr)


def parse_time(value):
    require(value.endswith("Z"), "Expected a UTC timestamp from VictoriaLogs")
    seconds, _, fraction = value.removesuffix("Z").partition(".")
    stamp = datetime.fromisoformat(seconds).replace(tzinfo=timezone.utc) - EPOCH
    return (stamp.days * 86_400 + stamp.seconds) * 1_000_000_000 + int(fraction.ljust(9, "0"))


def read_backend(backend, replay_id):
    query = f'{REPLAY_ID}:="{replay_id}"'
    rows = request(f"{backend.rstrip('/')}/select/logsql/query",
                   urlencode({"query": query}).encode(), "application/x-www-form-urlencoded")
    for line in rows.splitlines():
        row = json.loads(line)
        attrs = {key: value for key, value in row.items()
                 if key.startswith(("robot.", "ros.", "vda.")) and key != REPLAY_ID}
        timestamp = parse_time(row["_time"])
        yield Event(row["_msg"], timestamp, timestamp, attrs)


def verify_backend(backend, replay_id, expected):
    deadline = time.monotonic() + 15
    while True:
        actual = incident_report(read_backend(backend, replay_id))
        if actual == expected:
            return
        if time.monotonic() >= deadline:
            raise ValueError(f"Backend query differs from local replay: {actual}")
        time.sleep(0.25)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path, nargs="*", help="source capture files as used in examples/source")
    parser.add_argument("--base-ns", type=int, help="explicit Unix nanosecond anchor for legacy captures")
    parser.add_argument("--collector", help="OTLP HTTP base URL, e.g. http://127.0.0.1:4318")
    parser.add_argument("--backend", help="VictoriaLogs base URL, e.g. http://127.0.0.1:9428")
    args = parser.parse_args()
    if bool(args.collector) != bool(args.backend):
        parser.error("--collector and --backend must be supplied together")

    paths = args.captures or sorted(FIXTURES.glob("*.json"))
    demo_base_ns = time.time_ns() - 120_000_000_000 if args.collector and not args.captures else None
    initial, delayed = load_stages(paths, args.base_ns, demo_base_ns=demo_base_ns)
    before = incident_report(initial)
    after = incident_report(initial + delayed)
    if args.collector:
        replay_id = uuid4().hex
        send(args.collector, initial, replay_id)
        verify_backend(args.backend, replay_id, before)
        send(args.collector, delayed, replay_id)
        verify_backend(args.backend, replay_id, after)
        print(f"Collector and VictoriaLogs matched both replay stages ({replay_id})", file=sys.stderr)
    print(json.dumps({"before_delayed_delivery": before, "after_delayed_delivery": after}, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, URLError) as failure:
        sys.exit(f"Replay failed: {failure}")
