"""Record real Jazzy action exchanges using the NavigateToPose interface."""

import json
from pathlib import Path
import sys

import rclpy
from action_msgs.msg import GoalStatus
from nav2_msgs.action import NavigateToPose
from rclpy.action import ActionClient, ActionServer
from rclpy.executors import SingleThreadedExecutor

from robootel import incident_report, normalize_capture
from robootel.ros2 import ActionCapture


def main(output):
    records = []
    action_name = "/robootel_test/navigate_to_pose"
    capture = ActionCapture(fleet="native-ros", robot="amr-01",
                            producer="jazzy-action-server", action_name=action_name)
    rclpy.init()
    server_node = rclpy.create_node("robootel_test_server")
    client_node = rclpy.create_node("robootel_test_client")
    executor = SingleThreadedExecutor()
    executor.add_node(server_node)
    executor.add_node(client_node)

    def execute(goal_handle):
        records.append(capture.started(goal_handle))
        result = NavigateToPose.Result()
        if goal_handle.request.pose.pose.position.x == 1.0:
            goal_handle.succeed()
        else:
            result.error_code = 42  # Test server's synthetic domain error.
            goal_handle.abort()
        records.append(capture.resolved(goal_handle, result))
        return result

    def await_result(future):
        executor.spin_until_future_complete(future, timeout_sec=10)
        if not future.done():
            raise TimeoutError("ROS action call did not complete")
        return future.result()

    server = ActionServer(server_node, NavigateToPose, action_name, execute)
    client = ActionClient(client_node, NavigateToPose, action_name)
    try:
        if not client.wait_for_server(timeout_sec=10):
            raise TimeoutError("ROS action server did not become available")
        for position, expected in ((1.0, GoalStatus.STATUS_SUCCEEDED), (2.0, GoalStatus.STATUS_ABORTED)):
            request = NavigateToPose.Goal()
            request.pose.header.frame_id = "map"
            request.pose.pose.orientation.w = 1.0
            request.pose.pose.position.x = position
            goal = await_result(client.send_goal_async(request))
            if not goal.accepted or await_result(goal.get_result_async()).status != expected:
                raise ValueError("Unexpected action result from test server")
    finally:
        client.destroy()
        server.destroy()
        executor.shutdown()
        client_node.destroy_node()
        server_node.destroy_node()
        rclpy.shutdown()

    envelope = capture.envelope(records)
    report = incident_report(normalize_capture(envelope), include_timeline=True)
    if report["counts"] != {"failed": 1, "succeeded": 1}:
        raise ValueError(f"Unexpected native ROS capture: {report['counts']}")
    Path(output).write_text(json.dumps(envelope, indent=2) + "\n", encoding="utf-8")
    print(f"Captured and normalized {len(records)} native ROS action transitions")


if __name__ == "__main__":
    main(sys.argv[1])
