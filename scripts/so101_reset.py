"""Clear the hidden turn counter of the SO-101 follower servos.

Background: after calibration an STS3215 can keep an internal turn count that
is off by one turn (4096 steps). The normal position reading looks fine, but
the position controller drives away from its goal and the joint runs into its
end stop. See https://github.com/huggingface/lerobot/issues/5324.

Workaround: with torque off, switch to velocity mode and back to position
mode. Nothing is written permanently (the lock is closed around the writes).

Usage:
    python scripts/so101_reset.py
    SO101_FOLLOWER_PORT=/dev/tty.xyz python scripts/so101_reset.py

Exit code 0 if all servos are clean afterwards, 1 otherwise.
"""

import os
import sys
import time

from lerobot.robots.so_follower import SO101Follower, SO101FollowerConfig

PORT = os.environ.get("SO101_FOLLOWER_PORT", "/dev/tty.wchusbserial5C931286051")
ROBOT_ID = os.environ.get("SO101_FOLLOWER_ID", "follower")

bus = SO101Follower(SO101FollowerConfig(port=PORT, id=ROBOT_ID)).bus
bus.connect()
bus.disable_torque()


def rd(reg, motor):
    return bus.read(reg, motor, normalize=False)


def wr(reg, value, motor):
    bus.write(reg, motor, value, normalize=False)


def hidden_turns():
    """Names of the motors whose multi-turn reading differs from the normal one."""
    affected = []
    for motor in bus.motors:
        phase, normal = rd("Phase", motor), rd("Present_Position", motor)
        wr("Phase", phase | 0x10, motor)  # bit 4: report the multi-turn position
        time.sleep(0.05)
        extended = rd("Present_Position", motor)
        wr("Phase", phase, motor)
        time.sleep(0.05)
        if abs(extended - normal) > 2000:
            affected.append(motor)
    return affected


try:
    for motor in bus.motors:
        wr("Lock", 1, motor)
    before = hidden_turns()
    bus.set_operating_mode("velocity")
    time.sleep(0.3)
    bus.set_operating_mode("position")
    time.sleep(0.3)
    after = hidden_turns()
    for motor in bus.motors:
        wr("Lock", 0, motor)
finally:
    bus.disconnect()

print("Turn counter checked. Affected before:", ", ".join(before) or "none")
if after:
    print("ERROR: still affected:", ", ".join(after))
    sys.exit(1)
