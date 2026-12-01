"""Capture VDA state publications through a real MQTT broker."""

from datetime import datetime, timezone
import json
from pathlib import Path
import select
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time_ns

from paho.mqtt import client as mqtt

from robootel import EventRef, Outcome, incident_report, normalize_capture
from robootel.vda5050 import VdaCapture


TOPIC = "vda5050/v3/example/amr-01/state"
EXECUTION = "order-431/run-1"


def available_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def wait_for_broker(broker, port):
    deadline = monotonic() + 10
    while monotonic() < deadline and broker.poll() is None:
        try:
            with socket.create_connection(("127.0.0.1", port), 0.25):
                return
        except OSError:
            sleep(0.1)
    raise TimeoutError("Mosquitto did not start")


def publish(publisher, payload, *, retain=False):
    message = publisher.publish(TOPIC, json.dumps(payload), qos=1, retain=retain)
    message.wait_for_publish(timeout=5)
    if not message.is_published():
        raise TimeoutError("MQTT publisher did not receive an acknowledgement")


def collect_states(work, port):
    inventory = {"fleet": "native-vda", "robot": "amr-01", "topic": TOPIC, "producer": "state-reader",
                 "protocol_version": "3.0.0", "orders": {"order-431": EXECUTION}}
    config = work / "inventory.json"
    config.write_text(json.dumps(inventory), encoding="utf-8")
    publisher = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    publisher.connect("127.0.0.1", port)
    publisher.loop_start()
    try:
        stamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        state = {"version": "3.0.0", "timestamp": stamp, "headerId": 1, "manufacturer": "example",
                 "serialNumber": "amr-01", "orderId": "order-431", "orderUpdateId": 0,
                 "errors": [{"errorType": "drive_warning", "errorDescription": "discard this text"}]}
        publish(publisher, {**state, "headerId": 0}, retain=True)
        command = [sys.executable, "-m", "robootel.mqtt_capture", str(config),
                   "--port", str(port), "--limit", "3", "--timeout", "12"]
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as capture:
            try:
                ready, _, _ = select.select([capture.stderr], [], [], 8)
                if not ready or not capture.stderr.readline().startswith("Subscribed to"):
                    raise ValueError("VDA capture did not confirm subscription")
                publish(publisher, {**state, "orderId": "unknown"})
                publish(publisher, {**state, "version": "2.1.0"})
                publish(publisher, state)
                publish(publisher, state)
                publish(publisher, {**state, "headerId": 2})
                stdout, diagnostics = capture.communicate(timeout=15)
                if capture.returncode:
                    raise ValueError(diagnostics)
            finally:
                if capture.poll() is None:
                    capture.kill()
                    capture.communicate()
    finally:
        publisher.disconnect()
        publisher.loop_stop()
    print(diagnostics.strip())
    if "'retained': 1, 'unbound': 1, 'invalid': 1" not in diagnostics:
        raise ValueError(f"Did not verify ignored MQTT deliveries: {diagnostics}")
    return json.loads(stdout)


def main(output):
    output = Path(output)
    port = available_port()
    with TemporaryDirectory() as directory:
        work = Path(directory)
        config = work / "mosquitto.conf"
        config.write_text(f"listener {port} 127.0.0.1\nallow_anonymous true\npersistence false\n",
                          encoding="utf-8")
        with subprocess.Popen(["mosquitto", "-c", str(config)], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as broker:
            try:
                wait_for_broker(broker, port)
                states = collect_states(work, port)
            finally:
                broker.terminate()
                broker.wait(timeout=10)

    events = normalize_capture(states)
    if (len(states["records"]) != 3 or states["records"][0]["id"] != states["records"][1]["id"]
            or "errorDescription" in json.dumps(states)):
        raise ValueError("MQTT duplicate identity or field allowlist failed")
    report = incident_report(events, include_timeline=True)
    if report["counts"] != {"observed_only": 1} or len(report["missions"][0]["timeline"]) != 4:
        raise ValueError("Passive MQTT state did not stay observational or deduplicate")

    # A test controller publishes authority records separately. This is not an OEM controller capture.
    binding = VdaCapture(fleet="native-vda", robot="amr-01", protocol_version="3.0.0")
    now = time_ns()
    fault = EventRef("drive", "fault-1")
    authority = binding.envelope([
        binding.started(EXECUTION, EventRef("controller", "start-1"), now - 4_000_000_000),
        binding.resolved(EXECUTION, EventRef("controller", "result-1"), now, Outcome.TIMED_OUT,
                         primary_fault=fault),
        binding.fault(EXECUTION, fault, now - 1_000_000_000, component="drive", code="drive_timeout"),
    ])
    result = incident_report(events + normalize_capture(authority))
    mission, = result["missions"]
    if mission["status"] != "timed_out" or mission["primary_fault"]["status"] != "confirmed":
        raise ValueError("Independent authority and passive MQTT events did not join")
    for name, data in (("vda-mqtt.json", states), ("vda-test-authority.json", authority)):
        (output / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print("Verified native MQTT receipt, replay deduplication and separate authority")


if __name__ == "__main__":
    main(sys.argv[1])
