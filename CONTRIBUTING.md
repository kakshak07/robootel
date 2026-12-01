# Contributing to RoboOTel

Start with a concrete operational question and a representative source capture that you can share. Document the source version, the subject of the observation, the timebase, and who can assert a mission outcome or confirmed cause. The [design](DESIGN.md#conformance-and-rollout) describes how independent producers and consumers can validate proposed conventions.

## Verify changes locally

```sh
python3 -m unittest discover -s tests -v
python3 verify_examples.py
python3 -m robotics_replay
cmake -S cpp -B cpp/build -DPython3_EXECUTABLE="$(command -v python3)"
cmake --build cpp/build
ctest --test-dir cpp/build --output-on-failure
```

The Python tests cover normalization, query behavior, wire round trips and transport outcomes. CTest checks the native emitter against Python event values and the same incident query. For changes to transport or wire fields, also run the [Collector and VictoriaLogs replay](REPLAY.md#run-through-a-collector-and-backend).

## Propose a semantic convention or adapter

1. Describe the user question and why an existing OTel or robotics convention does not already express the same meaning.
2. Show the field's type, unit, identity scope, clock, required evidence, and behavior when evidence is unavailable. Separate immutable facts from collection metadata.
3. Provide a positive fixture and a case that must stay unknown, unresolved, or ineligible. Include a second independent source where possible.
4. For adapters, record the source and version, observed versus authoritative capabilities, supported field mapping, and a replay or verification command. Redistribute only approved and scrubbed fixtures and record their provenance.
5. Update the registry, integration guide, and tests when changing semantics. Make compatibility impact visible and preserve supported fixture behavior.

For vulnerability reports, use a private project-owner contact when available. Keep production telemetry, credentials, private endpoint names and unapproved recordings out of issues, pull requests and test fixtures.
