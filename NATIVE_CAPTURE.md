# Native ROS 2 and VDA 5050 capture

RoboOTel has two capture paths. A Python hook records execution at the ROS 2 action server. A read-only MQTT command records VDA 5050 state messages. Both produce the same versioned capture envelope, which the existing CLI can normalize and query. A fleet-controller hook records VDA mission outcomes independently of MQTT snapshots.

| Path | Evidence |
| --- | --- |
| ROS 2 Jazzy | CI uses real `rclpy` action requests and the Nav2 `NavigateToPose` message type. A small test server returns successful and aborted outcomes. Navigation, Gazebo and physical motion are outside this test. |
| VDA 5050 3.0.0 | CI publishes test state payloads over a real Mosquitto broker. It checks subscription, retransmission, retained handling, identity, protocol mismatch, and redaction of error descriptions. |
| VDA fleet authority | The test controller produces explicit start, timeout and fault records. A vendor fleet controller must supply its own authoritative transitions and order-to-execution inventory. |

The [Native integrations workflow](.github/workflows/native-integrations.yml) records both transports and verifies one incident query. Successful runs offer the `native-integration-test-captures` artifact, which contains the raw capture envelopes, ROS package versions, combined OTLP logs, and report. The workflow uses generated test inputs and outputs that are suitable for a public repository.

## Capture an authoritative ROS 2 action

Install ROS 2 Jazzy and the Nav2 message package on a supported Linux environment. Source its setup file. If you use a virtual environment, ensure it can import your ROS system packages. Install RoboOTel into the same environment.

```sh
source /opt/ros/jazzy/setup.bash
python3 -m venv --system-site-packages .venv
. .venv/bin/activate
python -m pip install .
python -m tests.integration.ros2_jazzy /tmp/robootel-ros2.json
robootel normalize /tmp/robootel-ros2.json > /tmp/robootel-ros2.otlp.json
robootel report --timeline /tmp/robootel-ros2.otlp.json
```

Embed `robootel.ros2.ActionCapture` in the application that owns a mission. Inside the server's execute callback, call `capture.started(goal_handle)` after the executing transition. Call `capture.resolved(goal_handle, result)` after the server has set succeeded, aborted or canceled. Use the same explicit `execution_id` for both records when a fleet scheduler owns the canonical ID. By default the hook uses the goal UUID. Store or enqueue the returned records outside the control loop, then use `capture.envelope(records)`.

Use a stable producer ID and retain each timestamp at the transition. Treat one goal as the whole mission only when that is how the application assigns authority. A subscriber reading a status feed cannot use this hook to infer a terminal occurrence time. [ROS 2 action design](https://design.ros2.org/articles/actions.html) · [Nav2 Jazzy NavigateToPose](https://api.nav2.org/actions/jazzy/navigatetopose.html)

## Capture VDA 5050 state over MQTT

```sh
python -m pip install '.[mqtt]'
```

Save an inventory with the broker topic and order binding provided by your fleet controller.

```json
{
  "fleet": "warehouse-west",
  "robot": "amr-01",
  "producer": "state-observer-west",
  "protocol_version": "3.0.0",
  "topic": "vda5050/v3/example/amr-01/state",
  "orders": {"order-431": "order-431/run-1"}
}
```

```sh
robootel-vda-capture inventory.json --host 127.0.0.1 --timeout 30 --limit 100 > vda-state.json
robootel normalize vda-state.json > vda-state.otlp.json
robootel report --timeline vda-state.otlp.json
```

The command subscribes to one exact state topic. It does not send robot commands. It skips unbound orders and, by default, retained deliveries. Use `--include-retained` only when the intended analysis needs stale snapshots. Use a read-only MQTT credential and `--tls` for authenticated deployments. The optional environment variables are `ROBOOTEL_MQTT_USERNAME` and `ROBOOTEL_MQTT_PASSWORD`. `--ca-file` selects the broker trust root. Diagnostics go to stderr and capture JSON goes to stdout. The command exits after its message limit, deadline, or a transport failure. It is a bounded capture tool for initial integration, with no claim of durable unattended delivery.

The captured occurrence time is the **state message's publication timestamp**. The observed time is local receipt. Neither establishes when an active error started. Identical publications retain the same event identity. Command and order contents, position, freeform error descriptions and unrelated payload fields stay outside the capture. The importer checks the topic, version and identities used by the adapter. A production deployment should validate the native schema and inventory policy for its source. [VDA 5050 releases](https://github.com/VDA5050/VDA5050/releases) · [Eclipse Paho Python client](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html)

## Add the VDA fleet authority

Use `robootel.vda5050.VdaCapture` at the controller that owns a terminal outcome. Pass `started`, `resolved`, and optionally `fault` the same execution ID as the inventory. Each method takes the originating `EventRef` and a Unix-nanosecond source timestamp. A completion can cite a producer-qualified raised fault when the authority explicitly supplies that reference.

Write the returned records using `capture.envelope(records)`. Query them with the passive capture.

```sh
robootel normalize vda-state.json vda-authority.json > vda-incident.otlp.json
robootel report --timeline vda-incident.otlp.json
```

A passive state alone stays `observed_only`, even when its payload lists an error. An independent controller decision produces the terminal outcome. Only the separately confirmed fault specified by that decision becomes the primary cause.
