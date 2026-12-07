#!/bin/zsh
# Clears the hidden turn counter of the follower servos, then starts
# teleoperation. Add "cam" as first argument for both cameras and the viewer:
#
#   scripts/so101_teleop.sh        arms only
#   scripts/so101_teleop.sh cam    arms, cameras, live view
#
# Ports and camera numbers can be overridden with environment variables.

FOLLOWER_PORT="${SO101_FOLLOWER_PORT:-/dev/tty.wchusbserial5C931286051}"
LEADER_PORT="${SO101_LEADER_PORT:-/dev/tty.wchusbserial5C931309991}"
WRIST_CAM="${SO101_WRIST_CAM:-0}"
FRONT_CAM="${SO101_FRONT_CAM:-1}"

source ~/miniforge3/bin/activate lerobot
cd "$(dirname "$0")"

SO101_FOLLOWER_PORT="$FOLLOWER_PORT" python so101_reset.py || exit 1

args=(
  --robot.type=so101_follower --robot.port="$FOLLOWER_PORT" --robot.id=follower
  --teleop.type=so101_leader --teleop.port="$LEADER_PORT" --teleop.id=leader
)

if [[ "$1" == "cam" ]]; then
  args+=(
    --robot.cameras="{ wrist: {type: opencv, index_or_path: $WRIST_CAM, width: 640, height: 480, fps: 30}, front: {type: opencv, index_or_path: $FRONT_CAM, width: 640, height: 480, fps: 30}}"
    --display_data=true
  )
fi

exec lerobot-teleoperate "${args[@]}"
