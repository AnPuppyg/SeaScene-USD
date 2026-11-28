import hashlib
import math

import numpy as np


PALETTE = [(1.0, 0.01, 0.01), (1.0, 1.0, 0.01), (0.01, 1.0, 0.01)]


def pixel_detections(image, target_ids, minimum_pixels=6):
    image = np.asarray(image)
    if image.ndim != 3 or image.shape[2] < 3 or not np.isfinite(image).all():
        raise ValueError("finite RGB image required")
    if not 1 <= len(target_ids) <= len(PALETTE):
        raise ValueError("one to three authored target appearances supported")
    red, green, blue = [image[..., channel].astype(float) for channel in range(3)]
    masks = [(red > 40) & (red > green * 1.8 + 10) & (red > blue * 1.8 + 10),
             (red > 50) & (green > 50) & (blue < np.minimum(red, green) * .45),
             (green > 40) & (green > red * 1.8 + 10) & (green > blue * 1.8 + 10)]
    detections = []
    for target_id, mask in zip(target_ids, masks):
        vertical, horizontal = np.where(mask)
        if len(horizontal) >= minimum_pixels:
            detections.append({"target_id": target_id, "pixels": int(len(horizontal)),
                               "bearing_x": float(2 * horizontal.mean() / max(1, image.shape[1] - 1) - 1),
                               "bearing_y": float(2 * vertical.mean() / max(1, image.shape[0] - 1) - 1),
                               "fraction": float(mask.mean())})
    return detections


class PixelObserver:
    def __init__(self, target_ids, dwell_s=.1, max_gap_s=.5):
        if not target_ids or len(set(target_ids)) != len(target_ids) or dwell_s <= 0 or max_gap_s <= 0:
            raise ValueError("unique targets and positive evidence intervals required")
        self.target_ids = list(target_ids)
        self.dwell_s, self.max_gap_s = dwell_s, max_gap_s
        self.detections = {}
        self.last_frame = -1
        self.last_time = None
        self.first_seen = {}

    def feed(self, frame_id, timestamp, detections, frame_hash):
        if frame_id <= self.last_frame or not math.isfinite(timestamp) or timestamp < 0 or (self.last_time is not None and timestamp <= self.last_time):
            raise ValueError("fresh monotonic sensor frame required")
        if not isinstance(frame_hash, str) or len(frame_hash) != 64:
            raise ValueError("frame SHA256 required")
        visible = {item["target_id"] for item in detections if item["target_id"] in self.target_ids and item["pixels"] >= 6}
        if self.last_time is not None and timestamp - self.last_time > self.max_gap_s:
            self.first_seen.clear()
        self.first_seen = {target: first for target, first in self.first_seen.items() if target in visible}
        for target_id in visible:
            first = self.first_seen.setdefault(target_id, {"time_s": timestamp, "frame_id": frame_id, "sha256": frame_hash})
            if timestamp - first["time_s"] + 1e-9 >= self.dwell_s:
                self.detections.setdefault(target_id, {"target_id": target_id, "time_s": timestamp, "frame_id": frame_id,
                                                       "sha256": frame_hash, "first_visible": dict(first),
                                                       "continuous_visible_s": timestamp - first["time_s"]})
        self.last_frame, self.last_time = frame_id, timestamp

    def update(self, position, orientation, dt, elapsed):
        return all(target in self.detections for target in self.target_ids)

    def record(self):
        return {"model": "authored_color_pixel_detector_v1", "required_target_ids": self.target_ids,
                "detections": list(self.detections.values()), "dwell_s": self.dwell_s,
                "scope": "actual underwater RGB pixels; known synthetic colors; no target coordinates, visibility oracle, or certified viewpoints"}


def image_sha256(image):
    return hashlib.sha256(np.ascontiguousarray(image).tobytes()).hexdigest()


def sonar_clearance(sonar_map, max_range_m, minimum=.1, min_range_m=0.0):
    sonar_map = np.asarray(sonar_map)
    if sonar_map.ndim != 2 or not sonar_map.size or not np.isfinite(sonar_map).all() or not 0 <= min_range_m < max_range_m:
        raise ValueError("finite native range-by-azimuth sonar map required")
    occupied = sonar_map > minimum
    rows, columns = np.where(occupied)
    center = (columns >= sonar_map.shape[1] * .35) & (columns <= sonar_map.shape[1] * .65)
    return float(min_range_m + (rows[center].min() + .5) * (max_range_m - min_range_m) / sonar_map.shape[0]) if center.any() else float(max_range_m)


class SensorSearchPolicy:
    def __init__(self, target_ids, bounds_xy, initial_position):
        self.target_ids = list(target_ids)
        self.bounds = bounds_xy
        self.position_anchor = list(initial_position)
        self.reset()

    def reset(self):
        self.phase = 0
        self.scanned_yaw = 0.0
        self.last_yaw = None
        self.last_time = None
        self.last_frame = -1

    def act_on_sonar(self, frame_id, timestamp, detections, found_ids, native_status,
                     intensity, max_range_m, odometry, *, min_range_m=0.0):
        """Return a command and clearance; missing or stale sonar must not authorize motion."""
        yaw = float(odometry["yaw"])
        hold = {"velocity_world_mps": [0.0, 0.0, 0.0], "yaw_rad": yaw,
                "source": "sonar_unavailable_hold"}
        if (frame_id <= self.last_frame or not math.isfinite(timestamp) or timestamp < 0
                or (self.last_time is not None and timestamp <= self.last_time)):
            return {**hold, "source": "sonar_stale_hold"}, None
        if native_status == "captured":
            try:
                clearance = sonar_clearance(intensity, max_range_m, min_range_m=min_range_m)
            except (TypeError, ValueError):
                pass
            else:
                return self.act(frame_id, timestamp, detections, found_ids, clearance, odometry), clearance
        self.last_yaw, self.last_time, self.last_frame = yaw, timestamp, frame_id
        return hold, None

    def act(self, frame_id, timestamp, detections, found_ids, clearance, odometry):
        if frame_id <= self.last_frame or not math.isfinite(clearance) or clearance < 0:
            raise ValueError("fresh sensor frame and valid sonar clearance required")
        yaw = float(odometry["yaw"])
        if self.last_time is not None and timestamp <= self.last_time:
            raise ValueError("sensor timestamps must increase")
        if self.last_yaw is not None:
            self.scanned_yaw += abs(math.atan2(math.sin(yaw - self.last_yaw), math.cos(yaw - self.last_yaw)))
        self.last_yaw, self.last_time, self.last_frame = yaw, timestamp, frame_id
        remaining = [item for item in detections if item["target_id"] not in found_ids]
        velocity = [0.0, 0.0, 0.0]
        desired_yaw = yaw + .25
        source = "scan"
        if remaining:
            target = max(remaining, key=lambda item: item["pixels"])
            desired_yaw = yaw - target["bearing_x"] * .5
            source = "RGB_target_bearing"
        elif self.scanned_yaw > 2 * math.pi:
            horizontal = (self.bounds[0][0] + self.bounds[1][0]) / 2
            vertical = (self.bounds[0][1] + self.bounds[1][1]) / 2
            offset_x = (self.bounds[1][0] - self.bounds[0][0]) * .2
            offset_y = (self.bounds[1][1] - self.bounds[0][1]) * .2
            waypoints = [(horizontal, vertical + offset_y), (horizontal + offset_x, vertical + offset_y),
                         (horizontal + offset_x, vertical - offset_y), (horizontal - offset_x, vertical - offset_y),
                         (horizontal - offset_x, vertical + offset_y)]
            waypoint = waypoints[self.phase % len(waypoints)]
            position = odometry["position_m"]
            delta = np.asarray(waypoint) - np.asarray(position[:2])
            if np.linalg.norm(delta) < .4:
                self.phase += 1
                self.scanned_yaw = 0.0
            else:
                velocity[:2] = (delta / max(1, np.linalg.norm(delta)) * .3).tolist()
                desired_yaw = math.atan2(delta[1], delta[0])
            source = "public_region_coverage"
        if clearance < 1.4:
            velocity[:2] = [0.0, 0.0]
            desired_yaw = yaw + .4
            source = "native_sonar_safety_turn"
        return {"velocity_world_mps": velocity, "yaw_rad": desired_yaw, "source": source}


class VelocityController:
    def __init__(self, initial_position):
        self.initial_position = list(initial_position)
        self.reset()

    def reset(self):
        self.command = {"velocity_world_mps": [0, 0, 0], "yaw_rad": 0.0}

    def target(self, position):
        return list(position)

    def force(self, position, velocity, dt):
        desired = self.command["velocity_world_mps"]
        return [max(-20, min(20, 20 * (desired[axis] - velocity[axis]) +
                             (30 * (self.initial_position[2] - position[2]) if axis == 2 else 0))) for axis in range(3)]

    def orientation(self):
        return [math.cos(self.command["yaw_rad"] / 2), 0, 0, math.sin(self.command["yaw_rad"] / 2)]

    def advance(self, detections):
        pass
