# RoboOTel

RoboOTel is an experimental, MIT-licensed library for recording robot mission outcomes and fault evidence in OpenTelemetry. A ROS 2 adapter, a fleet controller, and a native C++ producer can send their observations through the same Collector and use the same incident query.

The initial profile covers work starting, work completing, passive observations, and faults. It preserves the difference between an authoritative terminal outcome, a snapshot that mentions a failure, and a late fault that resolves an explicit cause reference.

| Component | Works in this checkout |
| --- | --- |
| Python 3.9+ | Typed event API, versioned registry, OTLP/HTTP JSON, an OTel logger bridge, capture-envelope adapters, file CLI, and incident queries |
| C++17 | Header-only emitters for mission start, completion, and raised faults with OTLP JSON output |
| Replay | Synthetic ROS 2/Nav2 and VDA 5050 envelopes and a local Collector plus VictoriaLogs round trip |

The [event contract](INTEGRATION.md#event-contract) is experimental. The repository includes source-shaped fixtures, and mapping to live source APIs remains pilot work. See the [design](DESIGN.md) for the longer-term architecture.

## Install and run

From a local checkout, create a virtual environment and install the package. Runtime dependencies are optional and depend on the integration you choose.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
robootel --version
robootel demo
```

The demo prints a timeout whose primary fault changes from pending to confirmed after the fault arrives. It runs from an installed package and needs no Collector. For a structured report, run `robootel demo --format json`.

From the checkout, normalize the included ROS 2 and VDA 5050 fixtures and query their shared events. Each capture records its own time anchor, so repeated normalization is deterministic.

```sh
robootel normalize examples/source/ros2.json examples/source/vda5050.json > /tmp/robootel-demo.otlp.json
robootel report --timeline /tmp/robootel-demo.otlp.json
robootel registry
```

To see the incident during and after delayed delivery, run `python -m robotics_replay` from the checkout. The [replay guide](REPLAY.md) walks through running the same query through a real Collector and VictoriaLogs.

## Record from Python

```python
from time import time_ns

from robootel import EventRef, Execution, HttpExporter, Observation, Outcome

execution = Execution("warehouse-west", "amr-17", "order-431/run-1")
start_clock = time_ns()
started = Observation(execution, EventRef("fleet-control", "run-431-start"), start_clock)
fault_ref = EventRef("drive-monitor", "drive-fault-802")
fault = Observation(execution, fault_ref, time_ns()).fault_raised(
    "drive", "drive_timeout", catalog="drive-controller-v1",
)
completed = Observation(execution, EventRef("fleet-control", "run-431-close"), time_ns())

events = [
    started.mission_started(),
    completed.mission_completed(Outcome.TIMED_OUT, primary_fault=fault_ref),
    fault,
]
receipt = HttpExporter("http://127.0.0.1:4318/v1/logs").export(
    events, service_name="warehouse-edge",
)
if receipt.rejected_records:
    print(f"Collector rejected {receipt.rejected_records} records: {receipt.warning}")
elif receipt.warning:
    print(receipt.warning)
```

Use timestamps supplied by your source when you are mapping historical data. Keep event IDs stable across retries. `HttpExporter` is synchronous and should run in a worker or gateway. An application that already owns an OpenTelemetry SDK can use the [logger bridge](INTEGRATION.md#use-an-existing-opentelemetry-sdk).

## Build and use C++

You need CMake 3.24+, a C++17 compiler, and Python 3.9+ for the cross-language check. CMake uses an installed nlohmann/json package when available. Otherwise it downloads a pinned release and verifies its SHA-256. Consumers that build without network access can provide the package ahead of time.

```sh
cmake -S cpp -B cpp/build -DPython3_EXECUTABLE="$(command -v python)"
cmake --build cpp/build
ctest --test-dir cpp/build --output-on-failure
cpp/build/robootel_example > /tmp/robootel-native.otlp.json
robootel report /tmp/robootel-native.otlp.json
```

Embed the `robootel::robootel` CMake target into an existing C++ project. The [native example](cpp/examples/mission.cpp) shows the API. The sample uses fixed timestamps for conformance. In an integration, supply event times from your source and send the encoded payload through your application’s transport outside time-sensitive callbacks.

```cmake
add_subdirectory(path/to/robootel/cpp robootel)
target_link_libraries(my_robot_app PRIVATE robootel::robootel)
```

Embedded builds default to the C++ library target and its nlohmann/json dependency. Set `ROBOOTEL_BUILD_TESTING=ON` to opt into RoboOTel's cross-language tests. The project requires Python for those tests.

## Project guide

- [Integration guide](INTEGRATION.md) covers the event contract, source timestamps, ROS 2, VDA 5050, and the Collector.
- [Replay guide](REPLAY.md) covers the example, comparison query, and backend setup.
- [Native capture guide](NATIVE_CAPTURE.md) covers the ROS 2 Jazzy action hook, VDA 5050 MQTT subscriber, and capture tests.
- [Design](DESIGN.md) and [adapter research](ADAPTERS.md) show where broader profiles fit.
- [Contributing](CONTRIBUTING.md) documents tests, fixture requirements, and how to propose a convention.
- [MIT license](LICENSE).
