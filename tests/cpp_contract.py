"""Compare the C++ example's complete event payload with Python constructors."""

import json
import subprocess
import sys

from robootel import EventRef, Execution, Observation, Outcome, decode_logs, encode_logs, incident_report


def main(binary):
    native = json.loads(subprocess.check_output([binary], text=True))
    execution = Execution("fleet", "amr-1", "job-42")
    fault = EventRef("drive", "fault-1")
    expected = [
        Observation(execution, EventRef("control", "start"), 100).mission_started(),
        Observation(execution, EventRef("control", "close"), 300, 310).mission_completed(
            Outcome.TIMED_OUT, duration_s=0.125, primary_fault=fault),
        Observation(execution, fault, 290, 350).fault_raised("drive", "drive_timeout", catalog="drive-1"),
    ]
    records = decode_logs(native)
    if records != expected:
        raise ValueError("C++ and Python emitted different event facts")
    scope = native["resourceLogs"][0]["scopeLogs"][0]["scope"]
    if scope != encode_logs(expected, service_name="native-demo")["resourceLogs"][0]["scopeLogs"][0]["scope"]:
        raise ValueError("Instrumentation scope differs across bindings")
    report = incident_report(records)
    if report["missions"][0]["primary_fault"]["code"] != "drive_timeout":
        raise ValueError("Common query did not resolve the C++ fault reference")


if __name__ == "__main__":
    main(sys.argv[1])
