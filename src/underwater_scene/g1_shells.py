"""Development-only solid panel assemblies; original B/C/D remain unchanged."""
import copy
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from .contracts import fingerprint
from .generator import ROOT, box_half_extents, generate, layout_fingerprint, load_catalog
from .validation import (Terrain, astar, boxes_overlap, build_grid, envelope_evidence_valid,
                         geometry_check, settings_with_defaults)

VERSION = 'g1-shells-1.0.0'
CHECKER_VERSION = 'g1-shell-check-1.0.0'
DEFAULTS = {
    'hull_underbody': {'length_m': 16., 'width_m': 8., 'bottom_clearance_m': 4.,
                       'chine_rise_m': 2., 'thickness_m': .25},
    'culvert': {'length_m': 16., 'inner_width_m': 6., 'inner_height_m': 4., 'thickness_m': .4},
}


def parameters(family, values=None):
    if family not in DEFAULTS:
        raise ValueError('unsupported G1 shell family')
    if values is not None and not isinstance(values, dict):
        raise ValueError('parameters must be an object')
    values = values or {}
    if set(values) - set(DEFAULTS[family]):
        raise ValueError('unknown shell parameter')
    result = {**DEFAULTS[family], **values}
    bounds = {'length_m': (6, 22), 'width_m': (3, 12), 'bottom_clearance_m': (1, 8),
              'chine_rise_m': (.5, 3), 'thickness_m': (.1, .8),
              'inner_width_m': (1, 10), 'inner_height_m': (1, 8)}
    for key, value in result.items():
        low, high = bounds[key]
        if type(value) not in (float, int) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f'{key} must be finite in [{low}, {high}]')
    return result


def panel(identifier, family, position, size, role, angle=0):
    return {'id': identifier, 'asset_id': 'beam', 'semantic': 'structure', 'layer': 'structures',
            'instanceable': True, 'pose': {'position_m': list(position),
                'orientation_wxyz': [math.cos(angle/2), math.sin(angle/2), 0, 0]},
            'collision': {'shape': 'box', 'size_m': list(size)},
            'assembly_id': family, 'structural_role': role}


def generate_shell(config, family, values=None):
    config.validate()
    if config.template != 'open_seabed' or type(config.seed) is not int or not 620001 <= config.seed <= 629999:
        raise ValueError('G1 shell requires open_seabed carrier and development seed')
    if config.terrain.get('base_z_m', 0) != 0 or any(o['amplitude_m'] != 0 for o in config.terrain['octaves']):
        raise ValueError('shell v1 requires flat zero seabed')
    if config.terrain.get('ecology', {}).get('count', 0) != 0:
        raise ValueError('shell ecology integration is not implemented')
    p = parameters(family, values)
    config = copy.deepcopy(config)
    config.terrain['g1'] = {'version': VERSION, 'family': family, 'parameters': p,
                             'carrier_template': 'open_seabed', 'difficulty': 'uncalibrated'}
    length, thickness = p['length_m'], p['thickness_m']
    if family == 'hull_underbody':
        width, clearance, rise = p['width_m'], p['bottom_clearance_m'], p['chine_rise_m']
        # Piecewise transverse shell: horizontal keel plus two inclined chine panels.
        sections = [(-width/2, clearance+rise), (-width/8, clearance),
                    (width/8, clearance), (width/2, clearance+rise)]
        parts = []
        for i, ((y0,z0),(y1,z1)) in enumerate(zip(sections, sections[1:])):
            angle = math.atan2(z1-z0, y1-y0)
            parts.append(panel(f'hull_panel_{i:02d}', family, [0,(y0+y1)/2,(z0+z1)/2+thickness/2],
                               [length, math.hypot(y1-y0,z1-z0)+thickness, thickness],
                               'keel' if i == 1 else 'chine', angle))
        # Set clearance to the measured lowest OBB point, including joint overlap.
        lowest = min(part['pose']['position_m'][2]-box_half_extents(part)[2] for part in parts)
        shift = clearance-lowest
        for part in parts:
            part['pose']['position_m'][2] += shift
        probe_z = clearance/2
        contact_pairs = [[parts[i]['id'], parts[i+1]['id']] for i in range(2)]
        support = 'prescribed_static_vessel_pose_not_buoyancy_or_ground_support'
        anchors = {}
        for name, part in zip(('port_chine', 'under_keel', 'starboard_chine'), parts):
            w,x,_,_ = part['pose']['orientation_wxyz']
            angle = 2*math.atan2(x,w)
            center = part['pose']['position_m']
            anchors[name] = [center[0], center[1]+thickness/2*math.sin(angle),
                             center[2]-thickness/2*math.cos(angle)]
    else:
        width, height = p['inner_width_m'], p['inner_height_m']
        outer_width = width+2*thickness
        parts = [panel('floor',family,[0,0,thickness/2],[length,outer_width,thickness],'floor'),
                 panel('roof',family,[0,0,thickness+height+thickness/2],[length,outer_width,thickness],'roof')]
        for sign, name in ((-1,'left_wall'),(1,'right_wall')):
            parts.append(panel(name,family,[0,sign*(width+thickness)/2,thickness+height/2],
                               [length,thickness,height+thickness],'wall'))
        contact_pairs = [[horizontal,vertical] for horizontal in ('floor','roof') for vertical in ('left_wall','right_wall')]
        probe_z = thickness+height/2
        support = 'static_panels_connected_to_grounded_floor_not_load_certification'
        anchors = {'entrance': [-length/2,0,probe_z], 'exit': [length/2,0,probe_z]}
    config.task['start']['position_m'] = [-length/2-2,0,probe_z]
    config.task['goal']['position_m'] = [length/2+2,0,probe_z]
    spec = generate(config)
    spec.instances = parts
    spec.terrain['generation_metadata']['g1'] = {**config.terrain['g1'], 'contact_pairs':contact_pairs,
        'support':support, 'anchors_m':anchors, 'axial_probe_z_m':probe_z,
        'geometry_scope':'solid individual planar panels; open portals; no full-assembly collider'}
    catalog = load_catalog()
    asset = catalog['assets']['beam']
    spec.dependencies = [{'id':'beam','version':catalog['version'],'recipe':asset['recipe'],'sha256':asset['sha256']}]
    spec.config_fingerprint = fingerprint(config.to_dict())
    spec.scene_id = 'g1-'+family+'-'+layout_fingerprint(spec)[:20]
    spec.validate()
    return config, spec


def check_shell(spec, config, settings=None):
    if set(settings or {})-{'resolution_m','max_cells','max_expansions','timeout_s'}:
        raise ValueError('only computational budgets may change; original safety settings fixed')
    settings = settings_with_defaults(settings)
    spec.validate(); config.validate()
    descriptor = config.terrain['g1']
    if descriptor['version'] != VERSION:
        raise ValueError('shell version mismatch')
    family = descriptor['family']
    _, expected = generate_shell(config, family, descriptor['parameters'])
    if fingerprint(spec.to_dict()) != fingerprint(expected.to_dict()):
        raise ValueError('shell does not match deterministic parameter replay')
    if not envelope_evidence_valid(config) or config.robot['safety_margin_m'] < .2:
        raise ValueError('original calibrated robot envelope and minimum .2m margin required')
    terrain = Terrain(spec)
    raw = geometry_check(spec,config,terrain,settings)
    meta = spec.terrain['generation_metadata']['g1']
    declared = {frozenset(pair) for pair in meta['contact_pairs']}
    by_id = {item['id']:item for item in spec.instances}
    adjacency = {key:set() for key in by_id}
    for pair in declared:
        a,b = pair
        if boxes_overlap(by_id[a],by_id[b],0):
            adjacency[a].add(b); adjacency[b].add(a)
    roots = {'hull_panel_01'} if family == 'hull_underbody' else {
        item['id'] for item in raw['classifications'] if item['classification'] in {'ground_supported','legal_partial_burial'}}
    connected = set(roots); pending = list(roots)
    while pending:
        for neighbor in adjacency[pending.pop()]-connected:
            connected.add(neighbor); pending.append(neighbor)
    failures = []
    for failure in raw['failures']:
        kind, ids = failure['type'], failure['ids']
        if kind == 'unexpected_intersection' and frozenset(ids) in declared:
            continue
        if kind in {'unsupported','support_orientation_not_supported'} and ids[0] in connected:
            item = next(x for x in raw['classifications'] if x['id']==ids[0])
            if item['penetration_upper_bound_m'] <= item['burial_limit_m']:
                continue
        failures.append(failure)
    failures.extend({'type':'disconnected_panel','ids':[key]} for key in by_id.keys()-connected)
    grid = build_grid(spec,config,terrain,settings)
    start,goal = [spec.task[key]['position_m'] for key in ('start','goal')]
    path,state = astar(grid,start,goal,settings)
    # Certify the axial route itself, so a path around the entire assembly cannot count.
    count = math.ceil(math.dist(start,goal)/(grid.resolution/4))+1
    probes = np.linspace(start,goal,count).tolist()
    blocked = [point for point in probes if grid.index(point) is None or grid.occupied[grid.index(point)]]
    return {'version':CHECKER_VERSION,'family':family,'geometry':'failed' if failures else 'passed',
        'passage':'failed' if blocked else 'passed','failures':failures,'original_C_geometry':raw,
        'support_model':meta['support'],'connected_panels':sorted(connected),
        'reachability':state,'reference_path_m':[grid.center(i) for i in path],
        'axial_path_m':probes,'blocked_axial_samples':blocked,'grid_inflation_m':grid.inflation,
        'robot_radius_m':grid.radius,'resolution_m':grid.resolution,
        'scene_sha256':fingerprint(spec.to_dict()),'config_sha256':fingerprint(config.to_dict()),
        'difficulty':'uncalibrated','physics':'not_run',
        'scope':'static prescribed vessel pose or grounded culvert; original conservative C grid; no D certificate'}


def export_shell(spec, config, output):
    from pxr import Sdf, Usd, UsdGeom
    from .usd_export import export_bundle
    report = check_shell(spec,config)
    bundle = export_bundle(spec,config,output)
    output = Path(output)
    family = config.terrain['g1']['family']
    stage = Usd.Stage.Open(str(output/'layers/structures.usda'))
    parent = UsdGeom.Xform.Define(stage,'/Scene/Assemblies/'+family).GetPrim()
    parent.CreateAttribute('g1:family',Sdf.ValueTypeNames.String).Set(family)
    parent.CreateAttribute('g1:version',Sdf.ValueTypeNames.String).Set(VERSION)
    parent.CreateAttribute('g1:supportModel',Sdf.ValueTypeNames.String).Set(report['support_model'])
    parent.CreateRelationship('g1:members').SetTargets(['/Scene/Structures/'+i['id'] for i in spec.instances])
    for item in spec.instances:
        prim = stage.GetPrimAtPath('/Scene/Structures/'+item['id'])
        prim.CreateAttribute('g1:role',Sdf.ValueTypeNames.String).Set(item['structural_role'])
        prim.CreateRelationship('g1:assembly').SetTargets([parent.GetPath()])
    for name,position in spec.terrain['generation_metadata']['g1']['anchors_m'].items():
        UsdGeom.Xform.Define(stage,str(parent.GetPath())+'/Anchors/'+name).AddTranslateOp().Set(tuple(position))
    stage.GetRootLayer().Save()
    bundle.versions['g1'] = {'generator':VERSION,'checker':CHECKER_VERSION,'family':family}
    bundle.save(output/'bundle.json')
    (output/'g1-check.json').write_text(json.dumps(report,indent=2)+'\n')
    integrity_path = output/'integrity.json'
    integrity = json.loads(integrity_path.read_text())
    for filename in ('g1_shells.py','g1.py'):
        (output/'source'/filename).write_bytes((ROOT/'src/underwater_scene'/filename).read_bytes())
    for relative in ['bundle.json','layers/structures.usda','g1-check.json','source/g1_shells.py','source/g1.py']:
        integrity['files_sha256'][relative] = hashlib.sha256((output/relative).read_bytes()).hexdigest()
    integrity_path.write_text(json.dumps(integrity,indent=2)+'\n')
    return bundle
