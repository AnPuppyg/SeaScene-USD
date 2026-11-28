import heapq
import hashlib
import json
import math
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import CONTRACT_VERSION
from .contracts import ValidationReport, fingerprint
from .generator import box_half_extents


VALIDATOR_VERSION = "c-1.1.0"
DEFAULT_SETTINGS = {
    "resolution_m": 0.5, "max_cells": 200000, "max_expansions": 150000, "timeout_s": 30,
    "support_tolerance_m": 0.15, "default_burial_limit_m": 0.35, "maximum_declared_burial_m": 1.0,
    "overlap_tolerance_m": 0.005, "path_tube_radius_m": 2.0,
    "reachability_enabled": True,
    "levels": {"easy": [1.0, 1.15], "medium": [1.15, 1.45], "hard": [1.45, 2.2]},
}


def settings_with_defaults(settings=None):
    result = {**DEFAULT_SETTINGS, **(settings or {})}
    if not 0.1 <= result["resolution_m"] <= 2 or not 1 <= result["max_cells"] <= 500000:
        raise ValueError("grid budget exceeded")
    if not 1 <= result["max_expansions"] <= 500000 or not 0 < result["timeout_s"] <= 120:
        raise ValueError("search budget exceeded")
    for name in ("support_tolerance_m", "default_burial_limit_m", "maximum_declared_burial_m", "overlap_tolerance_m", "path_tube_radius_m"):
        if not math.isfinite(result[name]) or result[name] < 0:
            raise ValueError(f"invalid {name}")
    intervals = result["levels"]
    if set(intervals) != {"easy", "medium", "hard"}:
        raise ValueError("three difficulty levels required")
    for interval in intervals.values():
        if len(interval) != 2 or not 1 <= interval[0] < interval[1] or not math.isfinite(interval[1]):
            raise ValueError("invalid difficulty interval")
    return result


def rotation_matrix(instance):
    scalar, first, second, third = instance["pose"]["orientation_wxyz"]
    return np.array([
        [1 - 2 * (second * second + third * third), 2 * (first * second - scalar * third), 2 * (first * third + scalar * second)],
        [2 * (first * second + scalar * third), 1 - 2 * (first * first + third * third), 2 * (second * third - scalar * first)],
        [2 * (first * third - scalar * second), 2 * (second * third + scalar * first), 1 - 2 * (first * first + second * second)],
    ])


def box_distance(points, instance):
    local = (np.asarray(points) - instance["pose"]["position_m"]) @ rotation_matrix(instance)
    return np.linalg.norm(np.maximum(np.abs(local) - np.asarray(instance["collision"]["size_m"]) / 2, 0), axis=-1)


def boxes_overlap(first, second, tolerance=0.005):
    center_delta = np.asarray(second["pose"]["position_m"]) - first["pose"]["position_m"]
    first_rotation, second_rotation = rotation_matrix(first), rotation_matrix(second)
    first_half = np.asarray(first["collision"]["size_m"]) / 2
    second_half = np.asarray(second["collision"]["size_m"]) / 2
    axes = [*first_rotation.T, *second_rotation.T]
    axes.extend(np.cross(first_axis, second_axis) for first_axis in first_rotation.T for second_axis in second_rotation.T)
    for axis in axes:
        norm = np.linalg.norm(axis)
        if norm < 1e-10:
            continue
        axis = axis / norm
        radius = np.abs(axis @ first_rotation) @ first_half + np.abs(axis @ second_rotation) @ second_half
        if abs(axis @ center_delta) >= radius - tolerance:
            return False
    return True


class Terrain:
    def __init__(self, spec):
        terrain = spec.terrain
        if terrain.get("type") != "heightfield_mesh":
            raise ValueError("C validator supports B regular heightfield mesh only")
        self.resolution = terrain["resolution"]
        vertices = np.asarray(terrain["vertices_m"], dtype=float)
        if vertices.shape != (self.resolution ** 2, 3) or not np.isfinite(vertices).all():
            raise ValueError("invalid terrain vertices")
        lattice = vertices.reshape(self.resolution, self.resolution, 3)
        self.horizontal = lattice[0, :, 0]
        self.vertical = lattice[:, 0, 1]
        self.heights = lattice[:, :, 2]
        if not np.allclose(lattice[:, :, 0], self.horizontal[None, :]) or not np.allclose(lattice[:, :, 1], self.vertical[:, None]):
            raise ValueError("terrain must be an XY lattice")
        if np.any(np.diff(self.horizontal) <= 0) or np.any(np.diff(self.vertical) <= 0):
            raise ValueError("terrain coordinates must increase")
        expected = []
        for row in range(self.resolution - 1):
            for column in range(self.resolution - 1):
                lower = row * self.resolution + column
                expected.extend([[lower, lower + 1, lower + self.resolution], [lower + 1, lower + self.resolution + 1, lower + self.resolution]])
        if terrain["triangles"] != expected:
            raise ValueError("terrain topology differs from B two-triangle lattice")

    def height(self, horizontal, vertical):
        column = int(np.clip(np.searchsorted(self.horizontal, horizontal, side="right") - 1, 0, self.resolution - 2))
        row = int(np.clip(np.searchsorted(self.vertical, vertical, side="right") - 1, 0, self.resolution - 2))
        along = (horizontal - self.horizontal[column]) / (self.horizontal[column + 1] - self.horizontal[column])
        across = (vertical - self.vertical[row]) / (self.vertical[row + 1] - self.vertical[row])
        if along + across <= 1:
            return float(self.heights[row, column] * (1 - along - across) + self.heights[row, column + 1] * along + self.heights[row + 1, column] * across)
        return float(self.heights[row + 1, column + 1] * (along + across - 1) + self.heights[row, column + 1] * (1 - across) + self.heights[row + 1, column] * (1 - along))

    def height_bounds(self, xmin, ymin, xmax, ymax):
        lower_column = max(0, np.searchsorted(self.horizontal, xmin, side="right") - 1)
        upper_column = min(self.resolution - 1, np.searchsorted(self.horizontal, xmax, side="left"))
        lower_row = max(0, np.searchsorted(self.vertical, ymin, side="right") - 1)
        upper_row = min(self.resolution - 1, np.searchsorted(self.vertical, ymax, side="left"))
        values = self.heights[lower_row:upper_row + 1, lower_column:upper_column + 1]
        return float(values.min()), float(values.max())

    def footprint_bounds(self, xmin, ymin, xmax, ymax):
        lower_column = max(0, int(np.searchsorted(self.horizontal, xmin, side="right") - 1))
        upper_column = min(self.resolution - 2, int(np.searchsorted(self.horizontal, xmax, side="left")))
        lower_row = max(0, int(np.searchsorted(self.vertical, ymin, side="right") - 1))
        upper_row = min(self.resolution - 2, int(np.searchsorted(self.vertical, ymax, side="left")))
        values = []
        for row in range(lower_row, upper_row + 1):
            for column in range(lower_column, upper_column + 1):
                corners = [np.array([self.horizontal[column + across], self.vertical[row + along], self.heights[row + along, column + across]])
                           for across, along in ((0, 0), (1, 0), (0, 1), (1, 1))]
                for indices in ((0, 1, 2), (1, 3, 2)):
                    polygon = [corners[index] for index in indices]
                    for axis, boundary, sign in ((0, xmin, 1), (0, xmax, -1), (1, ymin, 1), (1, ymax, -1)):
                        clipped = []
                        if not polygon:
                            break
                        for previous, current in zip(polygon[-1:] + polygon[:-1], polygon):
                            before = sign * (previous[axis] - boundary) >= -1e-10
                            after = sign * (current[axis] - boundary) >= -1e-10
                            if before != after:
                                fraction = (boundary - previous[axis]) / (current[axis] - previous[axis])
                                clipped.append(previous + fraction * (current - previous))
                            if after:
                                clipped.append(current)
                        polygon = clipped
                    values.extend(float(point[2]) for point in polygon)
        if not values:
            raise ValueError("object footprint lies outside terrain")
        return min(values), max(values)


def geometry_check(spec, config, terrain, settings):
    failures, classifications = [], []
    width, length = config.dimensions_m[:2]
    surface = spec.frame["surface_z_m"]
    boxes = []
    supported = set()
    for instance in spec.instances:
        center = np.asarray(instance["pose"]["position_m"], dtype=float)
        half = np.asarray(box_half_extents(instance))
        lower, upper = center - half, center + half
        boxes.append((instance, lower, upper))
        if lower[0] < -width / 2 - 1e-6 or upper[0] > width / 2 + 1e-6 or lower[1] < -length / 2 - 1e-6 or upper[1] > length / 2 + 1e-6 or upper[2] > surface + 1e-6:
            failures.append({"type": "out_of_bounds", "ids": [instance["id"]]})
        ground_min, ground_max = terrain.footprint_bounds(lower[0], lower[1], upper[0], upper[1])
        policy = instance.get("terrain_contact", {})
        burial_limit = policy.get("max_burial_m", settings["default_burial_limit_m"])
        if not isinstance(burial_limit, (int, float)) or not 0 <= burial_limit <= settings["maximum_declared_burial_m"]:
            failures.append({"type": "invalid_burial_policy", "ids": [instance["id"]]})
            burial_limit = 0
        penetration = max(0, ground_max - lower[2])
        gap = lower[2] - ground_max
        aligned = np.allclose(np.abs(rotation_matrix(instance)).max(axis=0), 1)
        if not aligned:
            classification = "support_orientation_not_supported"
        elif upper[2] < ground_min - 1e-6:
            classification = "fully_buried"
        elif penetration > burial_limit + 1e-6:
            classification = "excessive_burial"
        elif gap > settings["support_tolerance_m"]:
            classification = "unsupported"
        else:
            classification = "legal_partial_burial" if penetration > 0 else "ground_supported"
            supported.add(instance["id"])
        classifications.append({"id": instance["id"], "classification": classification, "ground_height_bounds_m": [ground_min, ground_max],
                                "aabb_bottom_z_m": float(lower[2]), "penetration_upper_bound_m": float(penetration), "burial_limit_m": burial_limit})
    candidates, intentional, exact = 0, [], []
    for index, (first, first_min, first_max) in enumerate(boxes):
        for second, second_min, second_max in boxes[index + 1:]:
            if np.any(first_min >= second_max) or np.any(second_min >= first_max):
                continue
            candidates += 1
            if not boxes_overlap(first, second, settings["overlap_tolerance_m"]):
                continue
            pair = [first["id"], second["id"]]
            if first.get("allowed_contact_group") and first.get("allowed_contact_group") == second.get("allowed_contact_group"):
                intentional.append(pair)
            else:
                exact.append(pair)
                failures.append({"type": "unexpected_intersection", "ids": pair})
    for unused in range(len(boxes)):
        added = set()
        for instance, lower, upper in boxes:
            if instance["id"] in supported:
                continue
            for support, support_min, support_max in boxes:
                if support["id"] not in supported:
                    continue
                rotation = rotation_matrix(instance)
                support_rotation = rotation_matrix(support)
                aligned = np.allclose(np.abs(rotation).max(axis=0), 1) and np.allclose(np.abs(support_rotation).max(axis=0), 1)
                xy_overlap = np.all(lower[:2] < support_max[:2]) and np.all(upper[:2] > support_min[:2])
                connected = instance.get("allowed_contact_group") and instance.get("allowed_contact_group") == support.get("allowed_contact_group") and boxes_overlap(instance, support, 0)
                if connected or aligned and xy_overlap and abs(lower[2] - support_max[2]) <= settings["support_tolerance_m"]:
                    added.add(instance["id"])
        if not added - supported:
            break
        supported.update(added)
    for item in classifications:
        if item["classification"] == "unsupported" and item["id"] in supported:
            item["classification"] = "object_supported"
        if item["classification"] in {"unsupported", "fully_buried", "excessive_burial", "support_orientation_not_supported"}:
            failures.append({"type": item["classification"], "ids": [item["id"]]})
    return {"status": "failed" if failures else "passed", "failures": failures, "classifications": classifications,
            "aabb_candidates": candidates, "sat_intersections": exact, "intentional_contact_pairs": intentional,
            "method": "AABB broad phase then 15-axis OBB SAT for box proxies; not visual-mesh intersection",
            "support_assumption": "triangle/rectangle clipping gives exact terrain extrema over axis-aligned box footprint; axis-permutation-aligned ground contacts/stacking or declared intersecting static assembly connected to ground; arbitrary tilted ground support unsupported; no stability/anchoring claim"}


@dataclass
class Grid:
    occupied: np.ndarray
    origin: np.ndarray
    resolution: float
    radius: float
    inflation: float
    terrain_top: np.ndarray

    def index(self, position):
        index = np.floor((np.asarray(position) - self.origin) / self.resolution).astype(int)
        if np.any(index < 0) or np.any(index >= self.occupied.shape):
            return None
        return tuple(int(value) for value in index)

    def center(self, index):
        return (self.origin + (np.asarray(index) + 0.5) * self.resolution).tolist()


def robot_radius(config):
    envelope = np.asarray(config.robot["envelope_size_m"], dtype=float)
    margin = config.robot["safety_margin_m"]
    if not np.isfinite(envelope).all() or np.any(envelope <= 0) or not math.isfinite(margin) or margin < 0:
        raise ValueError("invalid robot envelope")
    return float(np.linalg.norm(envelope / 2 + margin))


def envelope_evidence_valid(config):
    if config.robot.get("envelope_status") == "controlled_fixture":
        return True
    if config.robot.get("envelope_status") != "usd_static_bounds_calibrated":
        return False
    try:
        evidence = config.robot["envelope_evidence"]
        path = Path(evidence["path"])
        if hashlib.sha256(path.read_bytes()).hexdigest() != evidence["sha256"]:
            return False
        calibration = json.loads(path.read_text())
        if calibration["status"] != "passed" or calibration["model"] != config.robot["model"]:
            return False
        if any(actual < measured for actual, measured in zip(config.robot["envelope_size_m"], calibration["symmetric_envelope_size_m"])):
            return False
        return all(hashlib.sha256(Path(source).read_bytes()).hexdigest() == checksum for source, checksum in calibration["source_sha256"].items())
    except (OSError, KeyError, ValueError):
        return False


def build_grid(spec, config, terrain, settings):
    resolution = settings["resolution_m"]
    width, length = config.dimensions_m[:2]
    origin = np.array([-width / 2, -length / 2, float(terrain.heights.min())])
    upper = np.array([width / 2, length / 2, spec.frame["surface_z_m"]])
    shape = np.ceil((upper - origin) / resolution).astype(int)
    if np.any(shape <= 0) or int(np.prod(shape)) > settings["max_cells"]:
        raise ValueError("grid_cell_budget_exceeded")
    radius = robot_radius(config)
    inflation = radius + math.sqrt(3) * resolution / 2
    axes = [origin[axis] + (np.arange(shape[axis]) + 0.5) * resolution for axis in range(3)]
    coordinates = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1)
    occupied = np.any((coordinates - origin < inflation) | (upper - coordinates < inflation), axis=-1)
    terrain_top = np.empty(tuple(shape[:2]))
    for horizontal_index, horizontal in enumerate(axes[0]):
        for vertical_index, vertical in enumerate(axes[1]):
            terrain_top[horizontal_index, vertical_index] = terrain.height_bounds(horizontal - inflation, vertical - inflation, horizontal + inflation, vertical + inflation)[1]
    occupied |= coordinates[..., 2] - inflation <= terrain_top[..., None]
    flattened = coordinates.reshape(-1, 3)
    for instance in spec.instances:
        occupied |= (box_distance(flattened, instance) <= inflation).reshape(tuple(shape))
    return Grid(occupied, origin, resolution, radius, inflation, terrain_top)


def astar(grid, start, goal, settings):
    start_index, goal_index = grid.index(start), grid.index(goal)
    for name, index in (("start", start_index), ("goal", goal_index)):
        if index is None or grid.occupied[index]:
            return [], {"status": "failed", "reason": name + "_blocked_or_outside", "expansions": 0}
    started = time.monotonic()
    frontier = [(sum(abs(first - second) for first, second in zip(start_index, goal_index)), 0, start_index)]
    costs, parents = {start_index: 0}, {}
    expanded = 0
    while frontier:
        unused_priority, cost, current = heapq.heappop(frontier)
        if cost != costs[current]:
            continue
        if current == goal_index:
            indices = [current]
            while current != start_index:
                current = parents[current]
                indices.append(current)
            indices.reverse()
            return indices, {"status": "passed", "reason": "grid_path_found", "expansions": expanded, "search_s": time.monotonic() - started}
        expanded += 1
        if expanded > settings["max_expansions"] or time.monotonic() - started > settings["timeout_s"]:
            return [], {"status": "blocked", "reason": "astar_budget_exceeded", "expansions": expanded}
        for axis in range(3):
            for offset in (-1, 1):
                neighbor = list(current)
                neighbor[axis] += offset
                neighbor = tuple(neighbor)
                if not 0 <= neighbor[axis] < grid.occupied.shape[axis] or grid.occupied[neighbor]:
                    continue
                candidate_cost = cost + 1
                if candidate_cost < costs.get(neighbor, math.inf):
                    costs[neighbor] = candidate_cost
                    parents[neighbor] = current
                    heuristic = sum(abs(first - second) for first, second in zip(neighbor, goal_index))
                    heapq.heappush(frontier, (candidate_cost + heuristic, candidate_cost, neighbor))
    return [], {"status": "failed", "reason": "no_grid_path", "expansions": expanded, "search_s": time.monotonic() - started}


def path_metrics(spec, config, terrain, grid, indices, settings):
    centers = [grid.center(index) for index in indices]
    path = [list(spec.task["start"]["position_m"]), *centers, list(spec.task["goal"]["position_m"])]
    path = [point for index, point in enumerate(path) if not index or math.dist(point, path[index - 1]) > 1e-9]
    points = np.asarray(path)
    segments = np.diff(points, axis=0)
    lengths = np.linalg.norm(segments, axis=1)
    direct = float(np.linalg.norm(points[-1] - points[0]))
    total = float(lengths.sum())
    angles = [math.acos(float(np.clip(first @ second / (np.linalg.norm(first) * np.linalg.norm(second)), -1, 1))) for first, second in zip(segments, segments[1:])]
    object_distances = [box_distance(points, instance) for instance in spec.instances]
    boundary_distances = np.minimum(points[:, :2] + np.asarray(config.dimensions_m[:2]) / 2, np.asarray(config.dimensions_m[:2]) / 2 - points[:, :2]).min(axis=1)
    clearances = np.minimum(boundary_distances, spec.frame["surface_z_m"] - points[:, 2]) - grid.radius
    ground_clearance = [point[2] - terrain.height_bounds(point[0] - grid.radius, point[1] - grid.radius, point[0] + grid.radius, point[1] + grid.radius)[1] - grid.radius for point in points]
    clearances = np.minimum(clearances, ground_clearance)
    if object_distances:
        clearances = np.minimum(clearances, np.min(object_distances, axis=0) - grid.radius)
    nearby = sum(float(distances.min()) <= settings["path_tube_radius_m"] for distances in object_distances)
    metrics = {"direct_distance_m": direct, "path_length_m": total, "detour_ratio": total / direct if direct > 1e-9 else None,
               "tortuosity_rad_per_m": sum(angles) / total if total else 0,
               "path_nearby_object_count": nearby, "path_object_density_per_m": nearby / total if total else 0,
               "bottleneck_clearance_lower_bound_m": float(clearances.min()), "bottleneck_sample_spacing_max_m": float(lengths.max(initial=0)),
               "grid_center_path_cost_m": (len(indices) - 1) * grid.resolution,
               "grid_center_optimality": "shortest 6-connected unit-cost path only; endpoint connectors and continuous space not globally optimized",
               "clearance_method": "sampled robot-sphere surface gap, terrain tile upper bound; not exact continuous bottleneck",
               "density_method": "count of box proxies within configured radius of path vertices divided by path length"}
    return path, metrics


def validate_scene(spec, config, settings=None):
    settings = settings_with_defaults(settings)
    started = time.monotonic()
    checks = {"geometry": "not_run", "reachability": "not_run", "difficulty": "not_run"}
    report = ValidationReport(CONTRACT_VERSION, spec.scene_id, "not_run", [], checks, {}, [], {}, spec.terrain.get("generation_metadata", {}).get("adjustments", []))
    report.metrics = {"validator_version": VALIDATOR_VERSION, "requested_level": config.difficulty["requested"],
                      "scope": "static proxy geometry and conservative grid navigation, not dynamics or calibrated sensor realism",
                      "dynamics": "not_run", "settings": settings}
    try:
        spec.validate()
        config.validate()
        report.metrics.update({"validated_scene_fingerprint": fingerprint(spec.to_dict()), "validated_config_fingerprint": fingerprint(config.to_dict())})
        terrain = Terrain(spec)
        geometry = geometry_check(spec, config, terrain, settings)
        checks["geometry"] = geometry["status"]
        report.metrics["geometry"] = geometry
        is_search = spec.task.get("type") == "search"
        if is_search:
            from .search_validation import search_definition

            del checks["difficulty"]
            checks["search_observability"] = "not_run"
            try:
                search_definition(spec.task)
            except (ValueError, KeyError, TypeError) as error:
                checks["search_observability"] = "blocked"
                report.failure_reasons.append(f"invalid_or_unsupported_search_definition:{error}")
        if geometry["failures"]:
            report.failure_reasons.extend(f"{item['type']}:{','.join(item['ids'])}" for item in geometry["failures"])
        elif settings["reachability_enabled"]:
            grid = build_grid(spec, config, terrain, settings)
            report.grid = {"resolution_m": grid.resolution, "origin_m": grid.origin.tolist(), "shape_xyz": list(grid.occupied.shape),
                           "occupied_count": int(grid.occupied.sum()), "total_cells": int(grid.occupied.size),
                           "robot_radius_with_margin_m": grid.radius, "cell_certificate_inflation_m": grid.inflation,
                           "method": "sphere enclosing symmetric robot envelope plus safety margin; add half cell diagonal to certify every point in free cell; 6-face neighbors only",
                           "robot_envelope_status": config.robot.get("envelope_status", "unknown"), "envelope_evidence": config.robot.get("envelope_evidence"),
                           "cost": "one resolution_m per 6-connected edge; Manhattan heuristic; endpoints connect inside their certified cells"}
            if is_search:
                from .search_validation import validate_search

                if checks["search_observability"] == "blocked":
                    report.status = "blocked"
                    report.metrics["validation_s"] = time.monotonic() - started
                    report.validate()
                    return report
                observation, selected = validate_search(spec, config, terrain, grid, settings)
                report.metrics["search_observability"] = observation
                checks["search_observability"] = observation["status"]
                checks["reachability"] = observation["status"]
                if observation["status"] != "passed":
                    report.failure_reasons.append(observation["reason"])
                if selected:
                    report.reference_path_m = selected["path"]
                    report.metrics.update(selected["metrics"])
                report.metrics["search_difficulty"] = "not_run: navigation detour levels do not calibrate search difficulty"
                if not envelope_evidence_valid(config):
                    checks["robot_envelope"] = "blocked"
                    report.failure_reasons.append("robot_envelope_not_calibrated")
                report.status = "failed" if "failed" in checks.values() else "blocked" if "blocked" in checks.values() else "passed"
                report.metrics["validation_s"] = time.monotonic() - started
                report.validate()
                return report
            else:
                indices, search = astar(grid, spec.task["start"]["position_m"], spec.task["goal"]["position_m"], settings)
            checks["reachability"] = search["status"]
            report.metrics["search"] = search
            if not indices:
                report.failure_reasons.append(search["reason"])
            else:
                report.reference_path_m, metrics = path_metrics(spec, config, terrain, grid, indices, settings)
                report.metrics.update(metrics)
                level = config.difficulty["requested"]
                if metrics["detour_ratio"] is None:
                    checks["difficulty"] = "blocked"
                    report.failure_reasons.append("zero_distance_task_difficulty_undefined")
                elif level not in settings["levels"]:
                    checks["difficulty"] = "blocked"
                    report.failure_reasons.append("unsupported_difficulty_level")
                else:
                    lower, upper = settings["levels"][level]
                    ratio = metrics["detour_ratio"]
                    passed = lower <= ratio < upper or level == "hard" and ratio == upper
                    checks["difficulty"] = "passed" if passed else "failed"
                    report.metrics["difficulty_interval"] = [lower, upper]
                    if not passed:
                        report.failure_reasons.append("difficulty_outside_requested_interval")
                if not envelope_evidence_valid(config):
                    checks["robot_envelope"] = "blocked"
                    report.failure_reasons.append("robot_envelope_not_calibrated")
    except (ValueError, KeyError, TypeError, IndexError) as error:
        report.failure_reasons.append(f"invalid_or_unsupported_input:{error}")
        if checks["geometry"] == "not_run":
            checks["geometry"] = "failed"
        else:
            checks["reachability"] = "blocked"
    if "failed" in checks.values():
        report.status = "failed"
    elif "blocked" in checks.values():
        report.status = "blocked"
    elif all(state == "passed" for state in checks.values()):
        report.status = "passed"
    else:
        report.status = "not_run"
    report.metrics["validation_s"] = time.monotonic() - started
    report.validate()
    return report
