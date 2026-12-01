"""Capture bound VDA 5050 state messages from a read-only MQTT subscription."""

import argparse
import json
import math
import os
from pathlib import Path
import sys
from time import monotonic, time_ns

from .adapters import text
from .model import require
from .vda5050 import VdaCapture


def collect(args, inventory, mqtt) -> dict:
    capture = VdaCapture(fleet=text(inventory, "fleet"), robot=text(inventory, "robot"),
                         protocol_version=text(inventory, "protocol_version"))
    topic = text(inventory, "topic")
    parts = topic.split("/")
    require(len(parts) == 5 and all(parts) and parts[-1] == "state"
            and parts[1] == f"v{capture.protocol_version.split('.')[0]}"
            and "+" not in topic and "#" not in topic,
            "Inventory must specify one exact VDA 5050 state topic for the protocol")
    producer = text(inventory, "producer")
    orders = inventory.get("orders")
    require(isinstance(orders, dict) and bool(orders)
            and all(isinstance(order, str) and order.strip()
                    and isinstance(execution, str) and execution.strip()
                    for order, execution in orders.items()), "Inventory orders must map order IDs to execution IDs")
    records = []
    failure = None
    ignored = {"retained": 0, "unbound": 0, "invalid": 0}
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.connect_timeout = args.timeout
    username = os.environ.get("ROBOOTEL_MQTT_USERNAME")
    password = os.environ.get("ROBOOTEL_MQTT_PASSWORD")
    require(password is None or username is not None, "Set the MQTT username with the password")
    require(username is None or args.tls, "Use --tls when sending MQTT credentials")
    if username is not None:
        client.username_pw_set(username, password)
    if args.tls:
        client.tls_set(ca_certs=args.ca_file)

    def on_connect(connection, userdata, flags, reason, properties):
        nonlocal failure
        if reason.is_failure:
            failure = f"Broker rejected the connection: {reason}"
        elif connection.subscribe(topic, qos=1)[0] != mqtt.MQTT_ERR_SUCCESS:
            failure = "Could not request the state subscription"

    def on_subscribe(connection, userdata, mid, reasons, properties):
        nonlocal failure
        if not reasons or any(reason.is_failure for reason in reasons):
            failure = "Broker rejected the state subscription"
        else:
            print(f"Subscribed to {topic}", file=sys.stderr, flush=True)

    def on_message(connection, userdata, message):
        if len(records) >= args.limit:
            return
        if message.retain and not args.include_retained:
            ignored["retained"] += 1
            return
        try:
            require(len(message.payload) <= 1_048_576, "Oversized MQTT payload")
            payload = json.loads(message.payload)
            require(isinstance(payload, dict), "Expected an object")
            order = payload.get("orderId")
            if not isinstance(order, str) or order not in orders:
                ignored["unbound"] += 1
                return
            records.append(capture.state(topic=message.topic, payload=payload, producer=producer,
                                         execution_id=orders[order], received_ns=time_ns()))
        except (ValueError, TypeError) as error:
            ignored["invalid"] += 1
            if ignored["invalid"] == 1:
                print(f"Ignoring invalid VDA state ({type(error).__name__})", file=sys.stderr)

    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message
    deadline = monotonic() + args.timeout
    try:
        status = client.connect(args.host, args.port)
        require(status == mqtt.MQTT_ERR_SUCCESS, f"MQTT connection failed: {status}")
        while len(records) < args.limit and monotonic() < deadline:
            status = client.loop(timeout=max(0.0, min(0.25, deadline - monotonic())))
            require(failure is None, failure)
            require(status == mqtt.MQTT_ERR_SUCCESS, f"MQTT connection lost: {status}")
    finally:
        client.disconnect()
    print(f"Captured {len(records)} state messages; ignored {ignored}", file=sys.stderr)
    require(bool(records), "No bound state messages were captured before the deadline")
    return capture.envelope(records)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path, help="JSON inventory binding one state topic and its order IDs")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, help="broker port (1883 without TLS, 8883 with TLS)")
    parser.add_argument("--tls", action="store_true")
    parser.add_argument("--ca-file")
    parser.add_argument("--timeout", type=float, default=30, help="total capture deadline in seconds")
    parser.add_argument("--limit", type=int, default=100, help="maximum number of state messages to save")
    parser.add_argument("--include-retained", action="store_true")
    args = parser.parse_args()
    if args.port is None:
        args.port = 8883 if args.tls else 1883
    if args.ca_file and not args.tls:
        parser.error("--ca-file requires --tls")
    if not (1 <= args.port <= 65535 and math.isfinite(args.timeout) and args.timeout > 0 and args.limit > 0):
        parser.error("specify a valid port, increase --timeout above zero, and use a positive --limit")
    try:
        from paho.mqtt import client as mqtt
    except ImportError:
        print("MQTT capture requires the mqtt extra. Install with python -m pip install '.[mqtt]'.",
              file=sys.stderr)
        return 1
    try:
        inventory = json.loads(args.inventory.read_text(encoding="utf-8"))
        require(isinstance(inventory, dict), "Inventory must be a JSON object")
        result = collect(args, inventory, mqtt)
    except (OSError, ValueError) as error:
        print(f"robootel-vda-capture: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
