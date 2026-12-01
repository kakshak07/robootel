# RoboOTel example formats

## Versioned captures

The files in [source](source) are synthetic capture envelopes for ROS 2 action and diagnostics records and VDA 5050 controller and MQTT state records. Normalize both with their recorded clock anchor, then query the result.

```sh
robootel normalize examples/source/ros2.json examples/source/vda5050.json > /tmp/robootel-capture.json
robootel report --timeline /tmp/robootel-capture.json
```

## Earlier OTLP samples

[ros2.json](ros2.json) and [vda5050.json](vda5050.json) in this directory are the earlier v0.1 wire fixtures. Run `python3 verify_examples.py` from the checkout to exercise this format. These records predate producer-qualified references. Importing similar historical records into the current library requires trusted producer identity for each event and any referenced fault.
