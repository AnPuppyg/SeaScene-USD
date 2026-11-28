import hashlib
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import ClassVar

from . import CONTRACT_VERSION


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(value):
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


def vector(value, length, name):
    if not isinstance(value, list) or len(value) != length:
        raise ValueError(f"{name}: expected {length} numbers")
    if any(isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item) for item in value):
        raise ValueError(f"{name}: expected finite numbers")


def pose(value):
    vector(value["position_m"], 3, "position_m")
    vector(value["orientation_wxyz"], 4, "orientation_wxyz")
    if not math.isclose(sum(item * item for item in value["orientation_wxyz"]), 1.0, abs_tol=1e-6):
        raise ValueError("orientation_wxyz must have unit norm")


@dataclass
class Record:
    schema_version: str
    kind: ClassVar[str]

    def validate(self):
        if self.schema_version != CONTRACT_VERSION:
            raise ValueError(f"unsupported contract version: {self.schema_version}")
        canonical_json(asdict(self))

    def to_dict(self):
        self.validate()
        return {"kind": self.kind, **asdict(self)}

    def save(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False, allow_nan=False) + "\n")


@dataclass
class SceneConfig(Record):
    template: str
    dimensions_m: list
    terrain: dict
    assets: list
    task: dict
    difficulty: dict
    robot: dict
    water: dict
    seed: int
    generator_version: str
    kind: ClassVar[str] = "SceneConfig"

    def validate(self):
        super().validate()
        if self.template not in {"open_seabed", "piles", "pipeline", "coral_reef", "shipwreck", "cage"}:
            raise ValueError("unknown template")
        vector(self.dimensions_m, 3, "dimensions_m")
        if min(self.dimensions_m) <= 0 or type(self.seed) is not int or self.seed < 0:
            raise ValueError("positive dimensions and nonnegative integer seed required")
        if not self.generator_version:
            raise ValueError("generator_version is required")
        vector(self.robot["envelope_size_m"], 3, "envelope_size_m")
        if min(self.robot["envelope_size_m"]) <= 0 or self.robot["safety_margin_m"] < 0:
            raise ValueError("invalid robot envelope")
        if self.task["type"] not in {"go_to_goal", "obstacle_avoidance", "search"}:
            raise ValueError("unknown task")
        if self.task["goal_tolerance_m"] <= 0 or self.task["timeout_s"] <= 0:
            raise ValueError("invalid task thresholds")
        pose(self.task["start"])
        pose(self.task["goal"])
        vector(self.water["current_mps"], 3, "current_mps")
        vector(self.water["optics"]["attenuation_per_m_rgb"], 3, "attenuation_per_m_rgb")
        if min(self.water["optics"]["attenuation_per_m_rgb"]) < 0:
            raise ValueError("negative attenuation")


@dataclass
class SceneSpec(Record):
    scene_id: str
    config_fingerprint: str
    frame: dict
    terrain: dict
    instances: list
    task: dict
    dependencies: list
    kind: ClassVar[str] = "SceneSpec"

    def validate(self):
        super().validate()
        if self.frame.get("up_axis") != "Z" or self.frame.get("meters_per_unit") != 1.0 or self.frame.get("handedness") != "right":
            raise ValueError("unsupported frame in contract 1.0.0")
        vector([self.frame["surface_z_m"]], 1, "surface_z_m")
        identifiers = [item["id"] for item in self.instances]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("duplicate instance id")
        for item in self.instances:
            pose(item["pose"])
            vector(item["collision"]["size_m"], 3, "collision.size_m")
            if item["collision"]["shape"] != "box" or min(item["collision"]["size_m"]) <= 0:
                raise ValueError("A sample supports box proxies only")
            if not item["semantic"]:
                raise ValueError("semantic label required")
        pose(self.task["start"])
        pose(self.task["goal"])


@dataclass
class SceneBundle(Record):
    scene_id: str
    main_usd: str
    layers: dict
    task_file: str
    spec_file: str
    config_file: str
    asset_manifest: str
    versions: dict
    kind: ClassVar[str] = "SceneBundle"

    def validate(self):
        super().validate()
        for filename in [self.main_usd, self.task_file, self.spec_file, self.config_file, self.asset_manifest, *self.layers.values()]:
            if not filename or Path(filename).is_absolute() or ".." in Path(filename).parts:
                raise ValueError("bundle paths must be nonempty relative paths without traversal")

    def check_files(self, root):
        self.validate()
        root = Path(root).resolve()
        for filename in [self.main_usd, self.task_file, self.spec_file, self.config_file, self.asset_manifest, *self.layers.values()]:
            resolved = (root / filename).resolve()
            if not resolved.is_relative_to(root) or not resolved.is_file():
                raise ValueError(f"missing or escaping bundle file: {filename}")


@dataclass
class ValidationReport(Record):
    scene_id: str
    status: str
    failure_reasons: list
    checks: dict
    grid: dict
    reference_path_m: list
    metrics: dict
    adjustments: list
    kind: ClassVar[str] = "ValidationReport"

    def validate(self):
        super().validate()
        states = {"not_run", "passed", "failed", "blocked"}
        if self.status not in states or not self.checks or any(state not in states for state in self.checks.values()):
            raise ValueError("invalid validation state")
        if self.status == "passed" and any(state != "passed" for state in self.checks.values()):
            raise ValueError("unexecuted checks cannot pass")
        if self.status in {"failed", "blocked"} and not self.failure_reasons:
            raise ValueError("failure reasons required")
        for position in self.reference_path_m:
            vector(position, 3, "reference path")


@dataclass
class EpisodeResult(Record):
    scene_id: str
    policy: str
    seed: int
    status: str
    success: bool
    collision_events: list
    path_m: list
    elapsed_sim_s: float
    termination_reason: str
    sensors: dict
    kind: ClassVar[str] = "EpisodeResult"

    def validate(self):
        super().validate()
        if self.status not in {"not_run", "completed", "failed"} or type(self.success) is not bool:
            raise ValueError("invalid episode state")
        if type(self.seed) is not int or self.seed < 0 or self.elapsed_sim_s < 0:
            raise ValueError("invalid episode seed or duration")
        if self.status == "not_run" and (self.success or self.path_m or self.collision_events or self.elapsed_sim_s != 0):
            raise ValueError("unexecuted episode cannot contain results")
        if self.success and (self.status != "completed" or self.termination_reason not in {"goal_reached", "targets_found"} or self.collision_events):
            raise ValueError("success requires collision-free completed task episode")
        if self.success and self.termination_reason == "targets_found":
            search = self.sensors.get("search", {})
            required = search.get("required_target_ids", [])
            detected = {item["target_id"] for item in search.get("detections", [])}
            if not required or not set(required) <= detected:
                raise ValueError("search success requires detection evidence for every target")
        for position in self.path_m:
            vector(position, 3, "episode path")


RECORD_TYPES = {record.kind: record for record in (SceneConfig, SceneSpec, SceneBundle, ValidationReport, EpisodeResult)}


def load_record(path):
    data = json.loads(Path(path).read_text())
    record_type = RECORD_TYPES[data.pop("kind")]
    record = record_type(**data)
    record.validate()
    return record
