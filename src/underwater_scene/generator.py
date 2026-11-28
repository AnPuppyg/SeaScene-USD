import copy
import hashlib
import json
import math
import random
from pathlib import Path

from . import CONTRACT_VERSION
from .contracts import SceneConfig, SceneSpec, fingerprint, vector


GENERATOR_VERSION = "b-1.0.0"
ROOT = Path(__file__).resolve().parents[2]


def derived_seed(seed, layer, index=0):
    payload = f"{GENERATOR_VERSION}:{seed}:{layer}:{index}".encode()
    return int.from_bytes(hashlib.sha256(payload).digest()[:8], "big")


def load_config(path):
    data = json.loads(Path(path).read_text())
    ecology = data.pop("ecology", {})
    if data.pop("kind") != "SceneConfig":
        raise ValueError("SceneConfig required")
    config = SceneConfig(**data)
    config.terrain = {**config.terrain, "ecology": ecology or config.terrain.get("ecology", {})}
    validate_config(config)
    return config


def validate_config(config):
    config.validate()
    if config.generator_version != GENERATOR_VERSION:
        raise ValueError("generator version mismatch; do not silently regenerate old layouts")
    settings = config.terrain
    resolution = settings.get("resolution", 33)
    if type(resolution) is not int or not 3 <= resolution <= 129:
        raise ValueError("terrain resolution must be 3..129")
    octaves = settings.get("octaves", [])
    if not 1 <= len(octaves) <= 8:
        raise ValueError("one to eight noise octaves required")
    for octave in octaves:
        vector([octave["spacing_m"], octave["amplitude_m"]], 2, "noise octave")
        if octave["spacing_m"] <= 0 or octave["amplitude_m"] < 0:
            raise ValueError("invalid noise parameters")
    ecology = settings.get("ecology", {})
    if ecology.get("mode", "poisson") not in {"poisson", "cluster"}:
        raise ValueError("unknown ecology mode")
    if type(ecology.get("count", 28)) is not int or not 0 <= ecology.get("count", 28) <= 500:
        raise ValueError("ecology count must be 0..500")
    for key in ("min_distance_m", "cluster_sigma_m"):
        if ecology.get(key, 1) <= 0:
            raise ValueError(f"{key} must be positive")
    if type(ecology.get("cluster_count", 4)) is not int or not 1 <= ecology.get("cluster_count", 4) <= 50:
        raise ValueError("cluster_count must be 1..50")
    if not 0 <= ecology.get("max_slope_deg", 24) <= 90 or ecology.get("near_structure_boost", 1.4) < 0:
        raise ValueError("invalid ecology slope or structure boost")
    if config.task.get("clearance_radius_m", 1.4) <= 0:
        raise ValueError("clearance radius must be positive")
    for key in ("start", "goal"):
        position = config.task[key]["position_m"]
        if abs(position[0]) >= config.dimensions_m[0] / 2 or abs(position[1]) >= config.dimensions_m[1] / 2:
            raise ValueError("task anchor outside scene XY bounds")


def load_catalog(path=ROOT / "assets/catalog.json"):
    path = Path(path)
    data = json.loads(path.read_text())
    for asset in data["assets"].values():
        recipe = (path.parent / asset["recipe"]).resolve()
        if not recipe.is_relative_to(path.parent.resolve()) or not recipe.is_file():
            raise ValueError(f"missing/escaping asset recipe: {asset['recipe']}")
        asset["sha256"] = hashlib.sha256(recipe.read_bytes()).hexdigest()
        asset["recipe_data"] = json.loads(recipe.read_text())
    return data


def noise_at(seed, octave_index, spacing, position):
    horizontal = position[0] / spacing
    vertical = position[1] / spacing
    cell_x, cell_y = math.floor(horizontal), math.floor(vertical)
    blend_x, blend_y = horizontal - cell_x, vertical - cell_y
    blend_x = blend_x * blend_x * (3 - 2 * blend_x)
    blend_y = blend_y * blend_y * (3 - 2 * blend_y)
    corners = []
    for offset_y in (0, 1):
        row = []
        for offset_x in (0, 1):
            value_seed = derived_seed(seed, f"terrain:{octave_index}:{cell_x + offset_x}:{cell_y + offset_y}")
            row.append(random.Random(value_seed).uniform(-1, 1))
        corners.append(row[0] * (1 - blend_x) + row[1] * blend_x)
    return corners[0] * (1 - blend_y) + corners[1] * blend_y


def height_at(config, horizontal, vertical):
    return config.terrain.get("base_z_m", 0) + sum(
        octave["amplitude_m"] * noise_at(config.seed, index, octave["spacing_m"], (horizontal, vertical))
        for index, octave in enumerate(config.terrain["octaves"]))


def slope_at(config, horizontal, vertical):
    spacing = min(config.dimensions_m[:2]) / (config.terrain.get("resolution", 33) - 1)
    gradient_x = (height_at(config, horizontal + spacing / 2, vertical) - height_at(config, horizontal - spacing / 2, vertical)) / spacing
    gradient_y = (height_at(config, horizontal, vertical + spacing / 2) - height_at(config, horizontal, vertical - spacing / 2)) / spacing
    return math.degrees(math.atan(math.hypot(gradient_x, gradient_y)))


def make_terrain(config):
    resolution = config.terrain.get("resolution", 33)
    width, length = config.dimensions_m[:2]
    vertices, slopes, classes = [], [], []
    for row in range(resolution):
        for column in range(resolution):
            horizontal = -width / 2 + column * width / (resolution - 1)
            vertical = -length / 2 + row * length / (resolution - 1)
            height = height_at(config, horizontal, vertical)
            slope = slope_at(config, horizontal, vertical)
            vertices.append([round(horizontal, 8), round(vertical, 8), round(height, 8)])
            slopes.append(round(slope, 8))
            classes.append("rock" if slope >= config.terrain.get("rock_slope_deg", 18) else "gravel" if height > config.terrain.get("gravel_height_m", 0.1) else "sand")
    faces = []
    for row in range(resolution - 1):
        for column in range(resolution - 1):
            lower = row * resolution + column
            faces.extend([[lower, lower + 1, lower + resolution], [lower + 1, lower + resolution + 1, lower + resolution]])
    return {"type": "heightfield_mesh", "resolution": resolution, "vertices_m": vertices, "triangles": faces,
            "slope_deg": slopes, "height_class": classes, "collision": "static_triangle_mesh",
            "physical_material": {"static_friction": 0.6, "dynamic_friction": 0.5, "restitution": 0.0},
            "visual_materials": {"sand": [0.45, 0.37, 0.22], "gravel": [0.29, 0.3, 0.26], "rock": [0.23, 0.27, 0.3]}}


def make_task(config):
    task = copy.deepcopy(config.task)
    radius = max(task.get("clearance_radius_m", 1.4), math.hypot(*config.robot["envelope_size_m"][:2]) / 2 + config.robot["safety_margin_m"])
    task["reserved_regions"] = [{"id": key, "center_xy_m": task[key]["position_m"][:2], "radius_m": radius, "shape": "vertical_cylinder"} for key in ("start", "goal")]
    task["observation_validation"] = "not_run"
    for key in ("start", "goal"):
        position = task[key]["position_m"]
        if position[2] - config.robot["envelope_size_m"][2] / 2 - config.robot["safety_margin_m"] <= height_at(config, *position[:2]):
            raise ValueError("task anchor intersects procedural terrain at point sample")
    return task


def box_half_extents(instance):
    scalar, first, second, third = instance["pose"]["orientation_wxyz"]
    rotation = [[1 - 2 * (second ** 2 + third ** 2), 2 * (first * second - scalar * third), 2 * (first * third + scalar * second)],
                [2 * (first * second + scalar * third), 1 - 2 * (first ** 2 + third ** 2), 2 * (second * third - scalar * first)],
                [2 * (first * third - scalar * second), 2 * (second * third + scalar * first), 1 - 2 * (first ** 2 + second ** 2)]]
    return [sum(abs(coefficient) * size / 2 for coefficient, size in zip(row, instance["collision"]["size_m"])) for row in rotation]


def in_reserved(instance, task):
    position = instance["pose"]["position_m"]
    half_size = box_half_extents(instance)
    return any(math.hypot(max(abs(position[0] - region["center_xy_m"][0]) - half_size[0], 0),
                          max(abs(position[1] - region["center_xy_m"][1]) - half_size[1], 0)) < region["radius_m"]
               for region in task.get("reserved_regions", []))


def overlap(first, second, gap=0):
    first_half, second_half = box_half_extents(first), box_half_extents(second)
    return all(abs(first["pose"]["position_m"][axis] - second["pose"]["position_m"][axis]) < first_half[axis] + second_half[axis] + gap for axis in range(3))


def inside_scene(instance, dimensions):
    half_size = box_half_extents(instance)
    position = instance["pose"]["position_m"]
    return all(abs(position[axis]) + half_size[axis] <= dimensions[axis] / 2 for axis in (0, 1))


def make_instance(identifier, asset_id, position, size, catalog, orientation=None, group=None):
    asset = catalog["assets"][asset_id]
    return {"id": identifier, "asset_id": asset_id, "pose": {"position_m": [round(value, 8) for value in position], "orientation_wxyz": orientation or [1, 0, 0, 0]},
            "collision": {"shape": "box", "size_m": size}, "semantic": asset["semantic"],
            "layer": "structures" if asset["semantic"] == "structure" else "ecology", "instanceable": True,
            "allowed_contact_group": group}


def make_structures(config, task, catalog):
    stream = random.Random(derived_seed(config.seed, "structures"))
    instances = []
    width, length = config.dimensions_m[:2]
    rotation_y = [math.sqrt(0.5), 0, math.sqrt(0.5), 0]

    def place(asset_id, horizontal, vertical, height, size, orientation=None, group=None):
        instance = make_instance(f"structure_{len(instances):03d}", asset_id, [horizontal, vertical, height], size, catalog, orientation, group)
        if not in_reserved(instance, task) and inside_scene(instance, config.dimensions_m):
            instances.append(instance)

    if config.template == "piles":
        for column in (-0.25, 0, 0.25):
            for row in (-0.22, 0.22):
                horizontal, vertical = column * width + stream.uniform(-0.4, 0.4), row * length + stream.uniform(-0.4, 0.4)
                height = stream.uniform(2.5, 3.4)
                place("pile", horizontal, vertical, height_at(config, horizontal, vertical) + height / 2, [0.6, 0.6, height])
    elif config.template == "pipeline":
        vertical = 0.2 * length + stream.uniform(-0.6, 0.6)
        segment = width * 0.7 / 7
        for index in range(7):
            horizontal = (index - 3) * segment
            place("pipe", horizontal, vertical, height_at(config, horizontal, vertical) + 0.55, [0.7, 0.7, segment], rotation_y, "pipeline")
    elif config.template == "shipwreck":
        horizontal, vertical = stream.uniform(-1, 1), 0.15 * length
        ground = height_at(config, horizontal, vertical)
        for offset in (-1.1, 1.1):
            place("beam", horizontal, vertical + offset, ground + 0.8, [6, 0.3, 1.6], group="wreck")
        place("beam", horizontal, vertical, ground + 0.2, [6, 2.5, 0.4], group="wreck")
        place("pile", horizontal - 1, vertical, ground + 2.2, [0.3, 0.3, 4.4], group="wreck")
    elif config.template == "cage":
        horizontal, vertical = stream.uniform(-1, 1), 0.1 * length
        ground = height_at(config, horizontal, vertical)
        for offset_x in (-2, 2):
            for offset_y in (-2, 2):
                place("pile", horizontal + offset_x, vertical + offset_y, ground + 1.5, [0.2, 0.2, 3], group="cage")
        for height in (ground + 0.2, ground + 3):
            for offset in (-2, 2):
                place("beam", horizontal, vertical + offset, height, [4.2, 0.2, 0.2], group="cage")
                place("beam", horizontal + offset, vertical, height, [0.2, 4.2, 0.2], group="cage")
    elif config.template not in {"open_seabed", "coral_reef"}:
        raise ValueError("unsupported template")
    return instances


def scatter_ecology(config, task, catalog, structures, resample_index=0, bounds=None, retained=()):
    settings = config.terrain.get("ecology", {})
    stream = random.Random(derived_seed(config.seed, "ecology", resample_index))
    width, length = config.dimensions_m[:2]
    bounds = bounds or [-width / 2, -length / 2, width / 2, length / 2]
    target = settings.get("count", 28)
    centers = [(stream.uniform(bounds[0], bounds[2]), stream.uniform(bounds[1], bounds[3])) for _ in range(settings.get("cluster_count", 4))]
    mode = "cluster" if config.template == "coral_reef" else settings.get("mode", "poisson")
    output = []
    rejected = {"bounds": 0, "slope": 0, "reserved": 0, "spacing": 0, "structure": 0, "density": 0}
    boost = settings.get("near_structure_boost", 1.4)
    attempts = 0
    for attempt in range(max(target * 150, 1)):
        if len(output) >= target:
            break
        attempts += 1
        if mode == "cluster":
            center = stream.choice(centers)
            horizontal, vertical = stream.gauss(center[0], settings.get("cluster_sigma_m", 2)), stream.gauss(center[1], settings.get("cluster_sigma_m", 2))
        else:
            horizontal, vertical = stream.uniform(bounds[0], bounds[2]), stream.uniform(bounds[1], bounds[3])
        size = stream.uniform(0.3, 0.85)
        asset_id = "coral" if config.template == "coral_reef" or stream.random() < 0.3 else "rock"
        instance = make_instance(f"ecology_{resample_index}_{len(output):03d}", asset_id, [horizontal, vertical, height_at(config, horizontal, vertical) + size * 0.4], [size, size, size * 0.8], catalog)
        if not bounds[0] <= horizontal <= bounds[2] or not bounds[1] <= vertical <= bounds[3] or not inside_scene(instance, config.dimensions_m):
            rejected["bounds"] += 1
        elif slope_at(config, horizontal, vertical) > settings.get("max_slope_deg", 24):
            rejected["slope"] += 1
        elif in_reserved(instance, task):
            rejected["reserved"] += 1
        elif any(math.dist(instance["pose"]["position_m"][:2], other["pose"]["position_m"][:2]) < settings.get("min_distance_m", 1) or overlap(instance, other, 0.05) for other in [*retained, *output]):
            rejected["spacing"] += 1
        elif any(overlap(instance, other, 0.15) for other in structures):
            rejected["structure"] += 1
        else:
            distance = min((math.dist([horizontal, vertical], other["pose"]["position_m"][:2]) for other in structures), default=100)
            probability = (1 + boost * math.exp(-distance / 3)) / (1 + boost)
            if stream.random() > probability:
                rejected["density"] += 1
            else:
                output.append(instance)
    return output, {"requested": target, "accepted": len(output), "attempts": attempts, "rejected": rejected, "mode": mode, "exhausted": len(output) < target}


def layout_fingerprint(spec):
    return fingerprint({"frame": spec.frame, "terrain": spec.terrain, "instances": sorted(spec.instances, key=lambda item: item["id"]), "task": spec.task, "dependencies": spec.dependencies})


def generate(config):
    validate_config(config)
    catalog = load_catalog()
    declared = {item["id"] for item in config.assets}
    if not declared or declared - catalog["assets"].keys():
        raise ValueError("asset catalog mismatch")
    task = make_task(config)
    terrain = make_terrain(config)
    structures = make_structures(config, task, catalog)
    ecology, stats = scatter_ecology(config, task, catalog, structures)
    instances = structures + ecology
    used = {item["asset_id"] for item in instances}
    if used - declared:
        raise ValueError(f"undeclared assets: {used - declared}")
    terrain["generation_metadata"] = {"version": GENERATOR_VERSION, "streams": {layer: derived_seed(config.seed, layer) for layer in ("terrain", "structures", "ecology", "task")}, "ecology": stats,
                                      "template_fidelity": "procedural_blockout", "adjustments": []}
    dependencies = [{"id": identifier, "source": "project-authored primitive recipe", "version": catalog["version"], "recipe": catalog["assets"][identifier]["recipe"], "sha256": catalog["assets"][identifier]["sha256"]} for identifier in sorted(used)]
    spec = SceneSpec(CONTRACT_VERSION, f"{config.template}-{config.seed}-{fingerprint(config.to_dict())[:12]}", fingerprint(config.to_dict()),
                     {"up_axis": "Z", "meters_per_unit": 1.0, "handedness": "right", "surface_z_m": config.terrain.get("surface_z_m", config.dimensions_m[2] - 1)},
                     terrain, instances, task, dependencies)
    spec.validate()
    return spec
