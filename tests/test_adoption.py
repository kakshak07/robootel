"""Regression checks for the install, replay, and capture entry points."""

from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from robootel import incident_report, normalize_capture
from robootel.model import REPLAY_ID


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
BASE = 1_800_000_000_000_000_000


def capture(source):
    return json.loads((EXAMPLES / "source" / f"{source}.json").read_text(encoding="utf-8"))


def cli(*args):
    return subprocess.run([sys.executable, "-B", "-m", "robootel", *map(str, args)],
                          text=True, capture_output=True)


class AdoptionTests(unittest.TestCase):
    def test_cli_preserves_recorded_time_between_imports(self):
        path = EXAMPLES / "source" / "ros2.json"
        first = cli("normalize", path)
        second = cli("normalize", path)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(first.stdout, second.stdout)
        with TemporaryDirectory() as directory:
            files = [Path(directory) / filename for filename in ("first.json", "second.json")]
            files[0].write_text(first.stdout, encoding="utf-8")
            files[1].write_text(second.stdout, encoding="utf-8")
            report = cli("report", *files)
            self.assertEqual(report.returncode, 0, report.stderr)
            self.assertEqual(json.loads(report.stdout)["counts"], {"failed": 1, "open": 1, "succeeded": 1})

    def test_legacy_requires_anchor_and_never_guesses_producer(self):
        old = capture("ros2")
        old.pop("capture_version")
        old.pop("base_time_ns")
        with self.assertRaisesRegex(ValueError, "base_time_ns.*--base-ns"):
            normalize_capture(old)
        self.assertEqual(normalize_capture(old, BASE), normalize_capture(capture("ros2")))
        with self.assertRaisesRegex(ValueError, "disagrees"):
            normalize_capture(capture("ros2"), BASE + 1)
        report = cli("report", EXAMPLES / "ros2.json")
        self.assertNotEqual(report.returncode, 0)
        self.assertIn("ros2.json: Missing robot.producer.id", report.stderr)
        self.assertIn("python3 verify_examples.py", report.stderr)

    def test_absolute_time_requires_no_wall_clock_anchor(self):
        data = capture("ros2")
        data.pop("base_time_ns")
        record = deepcopy(data["records"][2])
        record.pop("source_ms")
        record["source_ns"] = str(BASE + 1)
        record["observed_ns"] = str(BASE + 10)
        data["records"] = [record]
        result, = normalize_capture(data)
        self.assertEqual((result.timestamp, result.observed), (BASE + 1, BASE + 10))
        self.assertEqual(incident_report([result])["counts"], {"failed": 1})
        record["source_ms"] = 1
        with self.assertRaisesRegex(ValueError, "Specify only one"):
            normalize_capture(data)

    def test_vda_versions_and_topic_are_validated(self):
        data = capture("vda5050")
        state = next(record for record in data["records"] if record["kind"] == "mqtt.state")
        expected = normalize_capture(data)
        data["protocol_version"] = "2.1.0"
        state["payload"]["version"] = "2.1.0"
        state["topic"] = "uagv/v2/demo/amr-01/state"
        self.assertEqual(normalize_capture(data), expected)
        state["topic"] = "uagv/v3/demo/amr-01/state"
        with self.assertRaisesRegex(ValueError, "topic .* disagrees"):
            normalize_capture(data)
        state["payload"]["version"] = "3.0.0"
        with self.assertRaisesRegex(ValueError, "payload version .* differs"):
            normalize_capture(data)
        state["payload"]["version"] = "99.0.0"
        with self.assertRaisesRegex(ValueError, "Unsupported VDA 5050 payload version"):
            normalize_capture(data)
        data["protocol_version"] = "99.0.0"
        with self.assertRaisesRegex(ValueError, "Unsupported VDA 5050 protocol_version"):
            normalize_capture(data)
        data["capture_version"] = 99
        with self.assertRaisesRegex(ValueError, "Unsupported capture_version 99"):
            normalize_capture(data)

    def test_report_separates_replay_scopes(self):
        event = normalize_capture(capture("ros2"))[0]
        replay = replace(event, attributes={**event.attributes, REPLAY_ID: "demo-1"})
        self.assertEqual(incident_report([replay])["counts"], {"open": 1})
        with self.assertRaisesRegex(ValueError, "mixes replay scopes"):
            incident_report([event, replay])

    def test_installed_demo_contract_and_timeline(self):
        text = cli("demo")
        self.assertEqual(text.returncode, 0, text.stderr)
        self.assertIn("pending", text.stdout)
        self.assertIn("confirmed (drive/drive_timeout)", text.stdout)
        structured = cli("demo", "--format", "json")
        self.assertEqual(structured.returncode, 0, structured.stderr)
        report = json.loads(structured.stdout)
        before = report["before_delayed_delivery"]
        after = report["after_delayed_delivery"]
        self.assertEqual(before["counts"], after["counts"])
        start, fault, close = after["missions"][0]["timeline"]
        self.assertLess(int(fault["time_unix_ns"]), int(close["time_unix_ns"]))
        self.assertGreater(int(fault["observed_unix_ns"]), int(close["time_unix_ns"]))
        self.assertEqual(close["duration_s"], 7.0)


if __name__ == "__main__":
    unittest.main()
