from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition, UnlessCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

START_POSE = {"zeros": {"right_shoulder_roll_joint": 0.4887, "right_elbow_joint": 0.1745,
                        "left_shoulder_roll_joint": 0.4887, "left_elbow_joint": 0.1745}}


def generate_launch_description():
    share = Path(get_package_share_directory("eldercare_robot_description"))
    urdf = (share / "urdf" / "eldercare_robot.urdf").read_text()
    gui = LaunchConfiguration("gui")
    return LaunchDescription([
        DeclareLaunchArgument("gui", default_value="true", description="Show the joint sliders"),
        Node(package="robot_state_publisher", executable="robot_state_publisher",
             parameters=[{"robot_description": urdf}]),
        Node(package="joint_state_publisher_gui", executable="joint_state_publisher_gui",
             parameters=[START_POSE], condition=IfCondition(gui)),
        Node(package="joint_state_publisher", executable="joint_state_publisher",
             parameters=[START_POSE], condition=UnlessCondition(gui)),
        Node(package="rviz2", executable="rviz2",
             arguments=["-d", str(share / "rviz" / "display.rviz")]),
    ])
