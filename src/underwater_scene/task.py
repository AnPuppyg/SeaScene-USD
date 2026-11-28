import math

from underwater_scene.contracts import EpisodeResult


TASK_VERSION = "d-1.2.0"
OBSERVATION = "goal_delta_xyz,quaternion_wxyz,world_velocity_xyz,world_angular_velocity_xyz,next_path_delta_xyz; truth-state, not visual/sonar"


def distance(first, second):
    return math.dist(first, second)


class Episode:
    def __init__(self, spec, policy, seed, initial_position):
        self.spec = spec
        self.policy = policy
        self.seed = seed
        self.path = [list(initial_position)]
        self.events = []
        self.active = set()
        self.elapsed = 0.0
        self.reason = None
        self.reward = 0.0
        self.pose_samples = []
        self.search = None
        if spec.task.get("type") == "search":
            from underwater_scene.search_task import SearchObserver

            self.search = SearchObserver(spec)

    def update(self, position, pair_forces, dt, in_bounds=True, effort=0.0, orientation=None):
        if self.reason:
            return 0.0
        if not math.isfinite(dt) or dt <= 0:
            raise ValueError("positive measured physics dt required")
        self.elapsed += dt
        previously_detected = len(self.search.detections) if self.search else 0
        finite = len(position) == 3 and all(math.isfinite(value) for value in position)
        previous_distance = distance(self.path[-1], self.spec.task["goal"]["position_m"])
        touching = set()
        for object_id, force in pair_forces.items():
            if len(force) != 3 or not all(math.isfinite(value) for value in force):
                finite = False
                continue
            magnitude = math.sqrt(sum(value * value for value in force))
            if magnitude > 0.1:
                touching.add(object_id)
                if object_id not in self.active:
                    self.events.append({"robot_id": "BlueROV", "object_id": object_id,
                                        "time_s": self.elapsed, "force_n": magnitude,
                                        "method": "PhysX summed all-link object-pair impulse / measured dt"})
        self.active = touching
        if finite:
            self.path.append(list(position))
            if orientation is not None:
                self.pose_samples.append({"time_s": self.elapsed, "position_m": list(position),
                                          "orientation_wxyz": list(orientation)})
        goal_distance = distance(position, self.spec.task["goal"]["position_m"]) if finite else math.inf
        if not finite:
            self.reason = "non_finite_state"
        elif self.events:
            self.reason = "collision"
        elif not in_bounds:
            self.reason = "out_of_bounds"
        elif self.elapsed > self.spec.task["timeout_s"] + 1e-8:
            self.reason = "timeout"
        elif self.search is not None:
            if orientation is None:
                raise ValueError("search requires actual robot orientation")
            if self.search.update(position, orientation, dt, self.elapsed):
                self.reason = "targets_found"
            elif self.elapsed >= self.spec.task["timeout_s"] - 1e-8:
                self.reason = "timeout"
        elif goal_distance <= self.spec.task["goal_tolerance_m"]:
            self.reason = "goal_reached"
        elif self.elapsed >= self.spec.task["timeout_s"] - 1e-8:
            self.reason = "timeout"
        reward = (previous_distance - goal_distance if finite else -10.0) - 0.001 * effort
        if self.search and finite:
            reward = 2.0 * (len(self.search.detections) - previously_detected) - .001 * effort - .001 * dt
        reward += 10.0 if self.reason in {"goal_reached", "targets_found"} else (-10.0 if self.reason and self.reason != "timeout" else 0.0)
        self.reward += reward
        return reward

    def result(self, sensors=None):
        sensors = dict(sensors or {"camera": "not_run", "imaging_sonar": "not_run", "policy_input": OBSERVATION})
        if self.search:
            sensors["search"] = self.search.record()
        if self.pose_samples:
            sensors["trajectory"] = {"frame": "scene_world_XYZ_m_WXYZ", "source": "actual robot state at task steps", "poses": self.pose_samples}
        result = EpisodeResult(schema_version="1.0.0", scene_id=self.spec.scene_id, policy=self.policy, seed=self.seed,
                               status="completed" if self.reason else "failed", success=self.reason in {"goal_reached", "targets_found"},
                               collision_events=self.events, path_m=self.path, elapsed_sim_s=self.elapsed,
                               termination_reason=self.reason or "budget_interrupted",
                               sensors=sensors)
        result.validate()
        return result


class PathPID:
    def __init__(self, path, kp=40.0, ki=0.15, kd=20.0, tolerance=0.35):
        if not path:
            raise ValueError("validated reference path required")
        self.path = self.compact(path)
        self.kp, self.ki, self.kd = kp, ki, kd
        self.tolerance = tolerance
        self.reset()

    @staticmethod
    def compact(path):
        compacted = []
        for point in path:
            if compacted and distance(compacted[-1], point) < 1e-9:
                continue
            while len(compacted) >= 2:
                before = [second - first for first, second in zip(compacted[-2], compacted[-1])]
                after = [second - first for first, second in zip(compacted[-1], point)]
                cross = [before[1] * after[2] - before[2] * after[1],
                         before[2] * after[0] - before[0] * after[2],
                         before[0] * after[1] - before[1] * after[0]]
                if sum(value * value for value in cross) > 1e-16 or sum(first * second for first, second in zip(before, after)) <= 0:
                    break
                compacted.pop()
            compacted.append(list(point))
        return compacted

    def reset(self):
        self.index = 0
        self.integral = [0.0] * 3

    def target(self, position):
        while self.index < len(self.path) - 1 and distance(position, self.path[self.index]) < self.tolerance:
            self.index += 1
        return self.path[self.index]

    def force(self, position, velocity, dt):
        target = self.target(position)
        error = [desired - actual for desired, actual in zip(target, position)]
        self.integral = [max(-2.0, min(2.0, total + delta * dt)) for total, delta in zip(self.integral, error)]
        return [max(-35.0, min(35.0, max(-25.0, min(25.0, self.kp * delta + self.ki * total)) - self.kd * speed))
                for delta, total, speed in zip(error, self.integral, velocity)]
