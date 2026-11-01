"""姿态分类：把人体框与关键点归为「直立 / 横躺 / 中间态」。

判定同时参考人体框宽高比与躯干倾角，两者都不可靠时返回中间态，
由状态机决定是否继续等待。
"""

from __future__ import annotations

import math

from ..detect.pose import LEFT_HIP, LEFT_SHOULDER, RIGHT_HIP, RIGHT_SHOULDER, PersonPose

UPRIGHT = "upright"
LYING = "lying"
NEUTRAL = "neutral"

MIN_KEYPOINT_SCORE = 0.3


def _midpoint(person: PersonPose, first: int, second: int) -> tuple[float, float] | None:
    if person.keypoint_scores[first] < MIN_KEYPOINT_SCORE or person.keypoint_scores[second] < MIN_KEYPOINT_SCORE:
        return None
    points = person.keypoints[[first, second]]
    return float(points[:, 0].mean()), float(points[:, 1].mean())


def shoulder_center(person: PersonPose) -> tuple[float, float] | None:
    return _midpoint(person, LEFT_SHOULDER, RIGHT_SHOULDER)


def hip_center(person: PersonPose) -> tuple[float, float] | None:
    return _midpoint(person, LEFT_HIP, RIGHT_HIP)


def torso_angle_deg(person: PersonPose) -> float | None:
    """躯干与竖直方向的夹角：0° 直立，90° 水平。关键点不可信时返回 None。"""
    shoulders = shoulder_center(person)
    hips = hip_center(person)
    if shoulders is None or hips is None:
        return None
    dx = shoulders[0] - hips[0]
    dy = hips[1] - shoulders[1]  # 图像坐标向下为正；肩在髋上方时 dy > 0
    if dy < 0:
        return 90.0
    if abs(dx) < 1e-6 and dy < 1e-6:
        return None
    return math.degrees(math.atan2(abs(dx), dy))


def classify_posture(
    person: PersonPose,
    upright_aspect_max: float = 0.9,
    lying_aspect_min: float = 1.15,
    upright_angle_max: float = 45.0,
    lying_angle_min: float = 60.0,
) -> str:
    """关键点可靠时以躯干角度为主。

    人体靠近镜头、下半身出框时，站立姿态的宽高比也可能接近 1，
    只看 bbox 会误判为中间态；此时躯干角度仍然可靠。
    """
    angle = torso_angle_deg(person)
    aspect = person.aspect
    if angle is not None:
        if angle >= lying_angle_min:
            return LYING
        if angle <= upright_angle_max and aspect < lying_aspect_min:
            return UPRIGHT
        return NEUTRAL
    if aspect >= lying_aspect_min:
        return LYING
    if aspect <= upright_aspect_max:
        return UPRIGHT
    return NEUTRAL
