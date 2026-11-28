import copy
import itertools
import math

import numpy as np

from .contracts import fingerprint
from .generator import ROOT, generate, layout_fingerprint, load_catalog, load_config
from .validation import (Terrain, astar, boxes_overlap, build_grid, envelope_evidence_valid,
                         geometry_check, settings_with_defaults)


VERSION = "g1-jacket-1.0.0"
CHECKER_VERSION = "g1-connected-box-check-1.0.0"
DEFAULTS = {"leg_spacing_m": 8.0, "height_m": 12.0, "bays": 2, "member_width_m": 0.3,
            "brace_mode": "alternating", "yaw_deg": 0.0}


def parameters(values=None):
    values = values or {}
    if set(values) - set(DEFAULTS):
        raise ValueError("unknown jacket parameter")
    result = {**DEFAULTS, **values}
    for key, lower, upper in (("leg_spacing_m", 2, 12), ("height_m", 3, 12),
                              ("member_width_m", 0.1, 0.8), ("yaw_deg", -180, 180)):
        value = result[key]
        if type(value) not in (int, float) or not math.isfinite(value) or not lower <= value <= upper:
            raise ValueError(f"{key} must be finite in [{lower}, {upper}]")
    if type(result["bays"]) is not int or not 1 <= result["bays"] <= 6:
        raise ValueError("bays must be integer 1..6")
    if result["brace_mode"] not in {"alternating", "none"}:
        raise ValueError("brace_mode must be alternating or none")
    if result["height_m"] / result["bays"] <= 2 * result["member_width_m"]:
        raise ValueError("bay height must exceed twice member width")
    return result


def development_config(seed=620001):
    from .feedback import apply_calibration

    if type(seed) is not int or not 620001 <= seed <= 629999:
        raise ValueError("G1 uses historical development pool 620001..629999 only")
    config = apply_calibration(load_config(ROOT / "configs/piles.json"), ROOT / "reports/c-envelope-20261024.json")
    config.template = "open_seabed"
    config.seed = seed
    config.dimensions_m = [32, 32, 16]
    config.terrain.update({"resolution": 9, "base_z_m": 0, "surface_z_m": 16,
                           "octaves": [{"spacing_m": 8, "amplitude_m": 0}], "ecology": {"count": 0}})
    config.task["start"]["position_m"] = [-12, 0, 2]
    config.task["goal"]["position_m"] = [12, 0, 2]
    return config


def member(identifier, first, second, width, role):
    direction = np.asarray(second) - first
    length = float(np.linalg.norm(direction))
    direction /= length
    scalar = math.sqrt((1 + direction[2]) / 2)
    quaternion = [scalar, -direction[1] / (2 * scalar), direction[0] / (2 * scalar), 0] if scalar > 1e-8 else [0, 1, 0, 0]
    return {"id": identifier, "asset_id": "beam", "semantic": "structure", "layer": "structures",
            "instanceable": True, "pose": {"position_m": ((np.asarray(first) + second) / 2).tolist(),
                                             "orientation_wxyz": quaternion},
            "collision": {"shape": "box", "size_m": [width, width, length + width]},
            "assembly_id": "jacket", "structural_role": role}


def generate_jacket(config, values=None):
    config.validate()
    if config.template != "open_seabed" or not 620001 <= config.seed <= 629999:
        raise ValueError("G1 requires explicit open_seabed transport and development seed")
    if any(octave["amplitude_m"] != 0 for octave in config.terrain["octaves"]) or config.terrain.get("base_z_m", 0) != 0:
        raise ValueError("jacket v1 requires flat zero seabed; sloped anchoring not implemented")
    if config.terrain.get("ecology", {}).get("count", 0) != 0:
        raise ValueError("jacket v1 ecology integration not implemented")
    values = parameters(values)
    config = copy.deepcopy(config)
    config.terrain["g1"] = {"version": VERSION, "family": "jacket", "parameters": values,
                             "carrier_template": "open_seabed", "difficulty": "uncalibrated"}
    spec = generate(config)
    spec.instances = []
    spacing, height, bays, width = [values[key] for key in ("leg_spacing_m", "height_m", "bays", "member_width_m")]
    angle = math.radians(values["yaw_deg"])
    nodes = {}
    for level in range(bays + 1):
        for corner, (horizontal, vertical) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
            horizontal, vertical = horizontal * spacing / 2, vertical * spacing / 2
            nodes[f"n{level}_{corner}"] = [horizontal * math.cos(angle) - vertical * math.sin(angle),
                                           horizontal * math.sin(angle) + vertical * math.cos(angle), level * height / bays]
    connections = {}

    def add(first, second, role):
        identifier = f"{role}_{len(spec.instances):03d}"
        spec.instances.append(member(identifier, nodes[first], nodes[second], width, role))
        connections[identifier] = [first, second]

    for level in range(bays + 1):
        for corner in range(4):
            add(f"n{level}_{corner}", f"n{level}_{(corner + 1) % 4}", "ring")
    for level in range(bays):
        for corner in range(4):
            add(f"n{level}_{corner}", f"n{level + 1}_{corner}", "leg")
            if values["brace_mode"] == "alternating":
                first, second = corner, (corner + 1) % 4
                if level % 2:
                    first, second = second, first
                add(f"n{level}_{first}", f"n{level + 1}_{second}", "brace")
    spec.terrain["generation_metadata"]["g1"] = {**config.terrain["g1"], "nodes_m": nodes, "member_nodes": connections,
        "anchors": {"entry": config.task["start"], "exit": config.task["goal"]},
        "support": "static connected frame rooted on flat seabed; no load-bearing or dynamic stability claim",
        "member_shape": "square section solid beams; not hollow circular tubes"}
    catalog = load_catalog()
    asset = catalog["assets"]["beam"]
    spec.dependencies = [{"id": "beam", "version": catalog["version"], "recipe": asset["recipe"], "sha256": asset["sha256"]}]
    spec.config_fingerprint = fingerprint(config.to_dict())
    spec.scene_id = "g1-jacket-" + layout_fingerprint(spec)[:20]
    spec.validate()
    return config, spec


def check_jacket(spec, config, settings=None):
    if set(settings or {}) - {"resolution_m", "max_cells", "max_expansions", "timeout_s"}:
        raise ValueError("G1 permits computational budgets only; original safety settings are fixed")
    settings = settings_with_defaults(settings)
    spec.validate()
    config.validate()
    descriptor = config.terrain["g1"]
    if descriptor["version"] != VERSION or descriptor["family"] != "jacket":
        raise ValueError("G1 version/family mismatch")
    unused, expected = generate_jacket(config, descriptor["parameters"])
    if fingerprint(spec.to_dict()) != fingerprint(expected.to_dict()):
        raise ValueError("G1 spec differs from deterministic parameter replay")
    if not envelope_evidence_valid(config):
        raise ValueError("original calibrated robot envelope evidence required")
    if config.robot["safety_margin_m"] < 0.2:
        raise ValueError("G1 requires the original minimum 0.2m safety margin")
    terrain = Terrain(spec)
    raw = geometry_check(spec, config, terrain, settings)
    metadata = spec.terrain["generation_metadata"]["g1"]
    connections = metadata["member_nodes"]
    declared = {frozenset((first, second)) for first, second in itertools.combinations(connections, 2)
                if set(connections[first]) & set(connections[second])}
    instances = {instance["id"]: instance for instance in spec.instances}
    adjacency = {identifier: set() for identifier in instances}
    for pair in declared:
        first, second = pair
        if boxes_overlap(instances[first], instances[second], 0):
            adjacency[first].add(second)
            adjacency[second].add(first)
    rooted = {item["id"] for item in raw["classifications"] if item["classification"] in {"ground_supported", "legal_partial_burial"}}
    pending = list(rooted)
    while pending:
        for neighbor in adjacency[pending.pop()] - rooted:
            rooted.add(neighbor)
            pending.append(neighbor)
    failures = []
    for failure in raw["failures"]:
        if failure["type"] == "unexpected_intersection" and frozenset(failure["ids"]) in declared:
            continue
        if failure["type"] in {"unsupported", "support_orientation_not_supported"} and failure["ids"][0] in rooted:
            classification = next(item for item in raw["classifications"] if item["id"] == failure["ids"][0])
            if classification["penetration_upper_bound_m"] <= classification["burial_limit_m"] + 1e-6:
                continue
        failures.append(failure)
    for identifier in instances.keys() - rooted:
        failures.append({"type": "not_connected_to_ground", "ids": [identifier]})
    grid = build_grid(spec, config, terrain, settings)
    indices, reachability = astar(grid, spec.task["start"]["position_m"], spec.task["goal"]["position_m"], settings)
    interior = [0, 0, 2]
    entry_indices, entry_state = astar(grid, spec.task["start"]["position_m"], interior, settings)
    exit_indices, exit_state = astar(grid, interior, spec.task["goal"]["position_m"], settings)
    return {"version": CHECKER_VERSION, "family": "jacket", "geometry": "failed" if failures else "passed",
            "scene_sha256": fingerprint(spec.to_dict()), "config_sha256": fingerprint(config.to_dict()),
            "passage": "passed" if entry_indices and exit_indices else "failed",
            "failures": failures, "original_C_geometry": raw, "connected_members": sorted(rooted),
            "declared_joint_pairs": len(declared), "reachability": reachability,
            "reference_path_m": [grid.center(index) for index in indices],
            "interior_probe_m": interior, "entry_to_interior": entry_state, "interior_to_exit": exit_state,
            "through_structure_path_m": [grid.center(index) for index in entry_indices + exit_indices[1:]] if entry_indices and exit_indices else [],
            "robot_radius_m": grid.radius, "grid_inflation_m": grid.inflation,
            "resolution_m": grid.resolution, "difficulty": "uncalibrated", "physics": "not_run",
            "scope": "G1 static connected boxes and original C conservative grid; no original C/D certificate"}


def export_jacket(spec, config, output):
    from pxr import Sdf, Usd, UsdGeom
    from .usd_export import export_bundle

    report = check_jacket(spec, config)
    bundle = export_bundle(spec, config, output)
    output = type(ROOT)(output)
    stage = Usd.Stage.Open(str(output / "layers/structures.usda"))
    parent = UsdGeom.Xform.Define(stage, "/Scene/Assemblies/Jacket").GetPrim()
    parent.CreateAttribute("g1:family", Sdf.ValueTypeNames.String).Set("jacket")
    parent.CreateAttribute("g1:version", Sdf.ValueTypeNames.String).Set(VERSION)
    parent.CreateRelationship("g1:members").SetTargets(["/Scene/Structures/" + instance["id"] for instance in spec.instances])
    for instance in spec.instances:
        prim = stage.GetPrimAtPath("/Scene/Structures/" + instance["id"])
        prim.CreateAttribute("g1:role", Sdf.ValueTypeNames.String).Set(instance["structural_role"])
        prim.CreateRelationship("g1:assembly").SetTargets([parent.GetPath()])
    stage.GetRootLayer().Save()
    import hashlib
    import json

    integrity_path = output / "integrity.json"
    integrity = json.loads(integrity_path.read_text())
    bundle.versions["g1"] = {"generator": VERSION, "checker": CHECKER_VERSION,
                              "assembly": "logical parent relationships; original B instance paths retained"}
    bundle.save(output / "bundle.json")
    integrity["files_sha256"]["bundle.json"] = hashlib.sha256((output / "bundle.json").read_bytes()).hexdigest()
    integrity["files_sha256"]["layers/structures.usda"] = hashlib.sha256((output / "layers/structures.usda").read_bytes()).hexdigest()
    for filename in ("g1.py",):
        source = output / "source" / filename
        source.write_bytes((ROOT / "src/underwater_scene" / filename).read_bytes())
        integrity["files_sha256"]["source/" + filename] = hashlib.sha256(source.read_bytes()).hexdigest()
    integrity_path.write_text(json.dumps(integrity, indent=2) + "\n")
    (output / "g1-check.json").write_text(json.dumps(report, indent=2) + "\n")
    return bundle
