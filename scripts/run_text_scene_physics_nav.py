"""Real Isaac Sim / MarineGym PhysX BlueROV navigation verification on a text-generated 7-layer USD scene."""

import argparse
import hashlib
import json
import math
import time
import traceback
from functools import partial
from pathlib import Path


VERSION = 'text-scene-physics-nav-0.1.0'


def seabed_height(x, y, seabed_cfg):
    if seabed_cfg.get('terrain_mode', 'flat') != 'undulating':
        return 0.0
    amp = float(seabed_cfg.get('amplitude_m', 0.38))
    phase = float(seabed_cfg.get('phase_rad', 0.0))
    return amp * (
        0.55 * math.sin(0.55 * x + phase) * math.cos(0.45 * y - 0.5 * phase)
        + 0.30 * math.sin(0.95 * y + 0.35 * x + 1.1 * phase)
        + 0.15 * math.cos(0.75 * x - 0.80 * y)
    )


def build_3d_reference_path(layout):
    """Lift 2D A* path_xy to a 3D culvert-centered, terrain-following reference path."""
    seabed_cfg = layout['seabed']
    path_xy = layout['reachability']['path_xy']
    start = list(layout['rov_start_m'])
    target = list(layout['target']['position'])
    goal_3d = [target[0], target[1], max(0.85, seabed_height(target[0], target[1], seabed_cfg) + 0.85)]

    culverts = [g for g in layout.get('g1_placements', []) if g['asset_id'] == 'g1_culvert']
    path_3d = [start]
    for pt in path_xy[1:-1]:
        x, y = float(pt[0]), float(pt[1])
        z = max(1.25, seabed_height(x, y, seabed_cfg) + 1.15)
        for c in culverts:
            fx0, fy0, fx1, fy1 = c['footprint_box_xy']
            if (fx0 - 0.8) <= x <= (fx1 + 0.8) and (fy0 - 0.3) <= y <= (fy1 + 0.3):
                # Center vertically inside the 2.0 m tall culvert (floor top at z_base+0.22, roof bottom at z_base+2.22)
                z = float(c['position'][2]) + 1.22
        path_3d.append([round(x, 4), round(y, 4), round(z, 4)])
    path_3d.append([round(v, 4) for v in goal_3d])
    return path_3d, goal_3d


def plot_trajectory(layout, path_3d, actual_xyz, result_info, png_path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.patches import Rectangle

    seabed_cfg = layout['seabed']
    w, d = float(seabed_cfg['width_m']), float(seabed_cfg['depth_m'])
    hx, hy = 0.5 * w, 0.5 * d

    fig, (ax_xy, ax_xz) = plt.subplots(1, 2, figsize=(14, 5.8), dpi=130)
    status_str = f"{result_info['termination_reason']} | sim={result_info['elapsed_sim_s']:.2f}s | collisions={result_info['collision_count']}"
    fig.suptitle(f"MarineGym PhysX BlueROV Culvert Traversal ({status_str})", fontsize=12)

    # Panel 1: Top-down XY
    ax_xy.set_title('Top-Down Trajectory (XY)')
    if seabed_cfg.get('terrain_mode') == 'undulating':
        xs = np.linspace(-hx, hx, 50)
        ys = np.linspace(-hy, hy, 40)
        XX, YY = np.meshgrid(xs, ys)
        ZZ = np.vectorize(lambda x, y: seabed_height(x, y, seabed_cfg))(XX, YY)
        ax_xy.contourf(XX, YY, ZZ, levels=10, cmap='YlOrBr', alpha=0.32)
    else:
        ax_xy.add_patch(Rectangle((-hx, -hy), w, d, facecolor='#f3ead8', edgecolor='#b5a482'))

    for g1 in layout.get('g1_placements', []):
        fx0, fy0, fx1, fy1 = g1['footprint_box_xy']
        ax_xy.add_patch(Rectangle((fx0, fy0), fx1 - fx0, fy1 - fy0, facecolor='none', edgecolor='#6f42c1', lw=1.2, ls=':'))
        for ox0, oy0, ox1, oy1 in g1['obstacle_boxes_xy']:
            ax_xy.add_patch(Rectangle((ox0, oy0), ox1 - ox0, oy1 - oy0, facecolor='#6f42c1', alpha=0.65, edgecolor='#222', lw=0.7))
        ax_xy.text(0.5 * (fx0 + fx1), fy1 + 0.25, g1['asset_id'], ha='center', va='bottom', fontsize=7.5, color='#4b2a88')

    for p in layout['placements']:
        bx0, by0, bx1, by1 = p['box_xy']
        color = '#d9534f' if p['role'] == 'target' else '#5cb85c'
        ax_xy.add_patch(Rectangle((bx0, by0), bx1 - bx0, by1 - by0, facecolor=color, alpha=0.65, edgecolor='#222', lw=0.8))

    ax_xy.plot([p[0] for p in path_3d], [p[1] for p in path_3d], color='#888', lw=1.5, ls='--', label='Planned A* 3D Path')
    ax_xy.plot([p[0] for p in actual_xyz], [p[1] for p in actual_xyz], color='#0275d8', lw=2.3, label='Actual PhysX BlueROV')
    ax_xy.scatter([actual_xyz[0][0]], [actual_xyz[0][1]], color='#0275d8', s=50, zorder=5)
    ax_xy.scatter([actual_xyz[-1][0]], [actual_xyz[-1][1]], color='#d9534f', marker='*', s=120, zorder=6, label='Final Pose')
    ax_xy.set_xlim(-hx - 0.5, hx + 0.5)
    ax_xy.set_ylim(-hy - 0.5, hy + 0.5)
    ax_xy.set_aspect('equal')
    ax_xy.set_xlabel('X (m)')
    ax_xy.set_ylabel('Y (m)')
    ax_xy.grid(True, ls='--', alpha=0.3)
    ax_xy.legend(loc='upper left', fontsize=8)

    # Panel 2: Side elevation XZ along the actual trajectory
    ax_xz.set_title('Side Elevation (XZ: Seabed Profile & Culvert Interior)')
    xs_line = np.linspace(-hx, hx, 120)
    zs_seabed = [seabed_height(float(x), float(actual_xyz[0][1]), seabed_cfg) for x in xs_line]
    ax_xz.fill_between(xs_line, -0.6, zs_seabed, color='#d9c7a3', alpha=0.7, label='Seabed (Y=0 slice)')

    for g1 in layout.get('g1_placements', []):
        if g1['asset_id'] == 'g1_culvert':
            fx0, _, fx1, _ = g1['footprint_box_xy']
            zb = float(g1['position'][2])
            ax_xz.add_patch(Rectangle((fx0, zb), fx1 - fx0, 0.22, facecolor='#6f42c1', alpha=0.75, label='Culvert Floor/Roof'))
            ax_xz.add_patch(Rectangle((fx0, zb + 2.22), fx1 - fx0, 0.22, facecolor='#6f42c1', alpha=0.75))

    ax_xz.plot([p[0] for p in path_3d], [p[2] for p in path_3d], color='#888', lw=1.5, ls='--', label='Planned Z')
    ax_xz.plot([p[0] for p in actual_xyz], [p[2] for p in actual_xyz], color='#0275d8', lw=2.3, label='Actual BlueROV Z')
    ax_xz.set_xlim(-hx - 0.5, hx + 0.5)
    ax_xz.set_ylim(-0.5, 3.2)
    ax_xz.set_xlabel('X (m)')
    ax_xz.set_ylabel('Z (m)')
    ax_xz.grid(True, ls='--', alpha=0.3)
    ax_xz.legend(loc='upper right', fontsize=8)

    plt.tight_layout()
    fig.savefig(png_path)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scene-dir', type=Path, required=True, help='Directory containing scene_standard.usda & layout_solution.json')
    parser.add_argument('--output', type=Path, required=True, help='New output directory for trajectory & report')
    parser.add_argument('--max-steps', type=int, default=2000)
    parser.add_argument('--goal-tol', type=float, default=0.5)
    args = parser.parse_args()

    scene_dir = args.scene_dir.resolve()
    layout = json.loads((scene_dir / 'layout_solution.json').read_text())
    if args.output.exists():
        parser.error('Output directory exists; choose a new directory: ' + str(args.output))
    args.output.mkdir(parents=True, exist_ok=False)
    report_path = args.output / 'physics-nav-report.json'

    path_3d, goal_3d = build_3d_reference_path(layout)
    start_3d = list(layout['rov_start_m'])

    from marinegym import init_simulation_app
    started = time.monotonic()
    application = init_simulation_app({'headless': True, 'enable_livestream': False})
    report = {
        'version': VERSION,
        'scene_dir': str(scene_dir),
        'app_start_s': round(time.monotonic() - started, 3),
        'start_m': start_3d,
        'goal_m': goal_3d,
        'planned_waypoints_count': len(path_3d),
        'scope': 'Real Isaac Sim 4.5 / MarineGym PhysX + T200 thruster + hydrodynamics BlueROV traversal on text-generated 7-layer scene',
    }

    try:
        import torch
        import omni.usd
        from pxr import PhysxSchema, Usd, UsdPhysics
        from tensordict import TensorDict
        from torchrl.data import BoundedTensorSpec, CompositeSpec, UnboundedContinuousTensorSpec
        from marinegym.envs.isaac_env import AgentSpec, IsaacEnv
        from marinegym.robots.drone import UnderwaterVehicle
        from marinegym.robots.drone.underwaterVehicle import call_with_state
        from marinegym.utils.torch import quat_axis, quat_rotate
        from omni.isaac.core.prims import RigidPrimView
        from omni.isaac.core.utils.prims import create_prim
        from torch.func import vmap
        from underwater_scene.marine_task import configuration
        from underwater_scene.search_task import attitude_error
        from underwater_scene.task import PathPID

        class TextSceneNavEnv(IsaacEnv):
            def __init__(self, cfg):
                self.controller_pid = PathPID(path_3d, kp=38.0, ki=0.15, kd=20.0, tolerance=0.4)
                super().__init__(cfg, True)
                self.dt = self.sim.get_physics_dt()
                self.drone.initialize()
                stage = omni.usd.get_context().get_stage()
                self.contact_filters = []
                for prim in Usd.PrimRange.Stage(stage, Usd.TraverseInstanceProxies()):
                    p = str(prim.GetPath())
                    if '/PublicScene/' in p and prim.HasAPI(UsdPhysics.CollisionAPI):
                        self.contact_filters.append(p)
                self.all_links = RigidPrimView(
                    self.drone.prim_paths_expr + '/.*',
                    name='nav_all_links',
                    track_contact_forces=True,
                    contact_filter_prim_paths_expr=self.contact_filters,
                    max_contact_count=16384,
                )
                self.all_links.initialize()
                self.last_actions = torch.zeros(1, 1, self.drone.num_rotors, device=self.device)
                self.step_contact_force_n = 0.0
                self.step_contact_object = None
                self.reset()

            def _design_scene(self):
                self.drone, _ = UnderwaterVehicle.make('BlueROV', 'LeePositionController')
                for layer_name in ('seabed', 'structures', 'targets'):
                    create_prim(
                        f'/World/envs/env_0/PublicScene/{layer_name}',
                        usd_path=str(scene_dir / f'{layer_name}.usda'),
                    )
                self.drone.spawn(translations=[tuple(start_3d)])
                stage = omni.usd.get_context().get_stage()
                for prim in Usd.PrimRange(stage.GetPrimAtPath('/World/envs/env_0')):
                    if prim.HasAPI(UsdPhysics.RigidBodyAPI):
                        PhysxSchema.PhysxContactReportAPI.Apply(prim).CreateThresholdAttr(0.0)
                return []

            def _set_specs(self):
                self.observation_spec = CompositeSpec({'agents': CompositeSpec({
                    'observation': UnboundedContinuousTensorSpec((1, 16), device=self.device)
                })}).expand(1).to(self.device)
                self.action_spec = CompositeSpec({'agents': CompositeSpec({
                    'action': BoundedTensorSpec(-1, 1, (1, self.drone.num_rotors), device=self.device)
                })}).expand(1).to(self.device)
                self.reward_spec = CompositeSpec({'agents': CompositeSpec({
                    'reward': UnboundedContinuousTensorSpec((1, 1), device=self.device)
                })}).expand(1).to(self.device)
                self.agent_spec['drone'] = AgentSpec(
                    'drone', 1, observation_key=('agents', 'observation'),
                    action_key=('agents', 'action'), reward_key=('agents', 'reward'),
                )

            def _reset_idx(self, env_ids):
                self.drone._reset_idx(env_ids, False)
                pos = torch.tensor([start_3d], device=self.device, dtype=torch.float32).unsqueeze(1)
                ori = torch.tensor([[1.0, 0.0, 0.0, 0.0]], device=self.device, dtype=torch.float32).unsqueeze(1)
                self.drone.set_world_poses(pos + self.envs_positions[env_ids].unsqueeze(1), ori, env_ids)
                self.drone.set_velocities(torch.zeros(1, 1, 6, device=self.device), env_ids)
                self.drone.flow_vels[env_ids] = 0
                self.drone.flow_noise_scale[env_ids] = 0
                self.drone.forces[env_ids] = 0
                self.controller_pid.reset()

            def _pre_sim_step(self, tensordict):
                self.last_actions = tensordict['agents', 'action'].clamp(-1, 1)
                self.drone.get_state()
                thrusts, _ = vmap(vmap(partial(call_with_state, self.drone.rotors), randomness='different'), randomness='same')(
                    self.last_actions, self.drone.rotor_params
                )
                self.drone.thrusts[..., 0] = thrusts
                self.drone.forces[:], self.drone.torques[:] = self.drone.apply_hydrodynamic_forces(self.drone.flow_vels)
                _, rotations = self.drone.rotors_view.get_world_poses(usd=False)
                thrust_world = quat_rotate(rotations, self.drone.thrusts)
                _, base_rotations = self.drone.get_world_poses()
                hydro_world = quat_rotate(base_rotations, self.drone.forces)
                torque_world = quat_rotate(base_rotations, self.drone.torques)
                forces = torch.zeros(self.all_links.count, 3, device=self.device)
                torques = torch.zeros_like(forces)
                for link_index, path in enumerate(self.all_links.prim_paths):
                    if path.endswith('base_link'):
                        forces[link_index] = hydro_world[0, 0]
                        torques[link_index] = torque_world[0, 0]
                    else:
                        rotor_index = int(path.rsplit('rotor_', 1)[1])
                        forces[link_index] = thrust_world[0, 0, rotor_index]
                self.all_links.apply_forces_and_torques_at_pos(forces, torques, is_global=True)

            def _post_sim_step(self, tensordict):
                matrix = self.all_links.get_contact_force_matrix(dt=self.dt).cpu().tolist()
                max_f = 0.0
                hit_obj = None
                for row in matrix:
                    for fi, force in enumerate(row):
                        mag = math.sqrt(sum(v * v for v in force))
                        if mag > max_f:
                            max_f = mag
                            hit_obj = self.contact_filters[fi]
                self.step_contact_force_n = max_f
                self.step_contact_object = hit_obj

            def _compute_state_and_obs(self):
                return TensorDict({'agents': {'observation': torch.zeros(1, 1, 16, device=self.device)}}, self.batch_size)

            def _compute_reward_and_done(self):
                return TensorDict({
                    'agents': {'reward': torch.zeros(1, 1, 1, device=self.device)},
                    'done': torch.zeros(1, 1, dtype=torch.bool, device=self.device),
                    'terminated': torch.zeros(1, 1, dtype=torch.bool, device=self.device),
                    'truncated': torch.zeros(1, 1, dtype=torch.bool, device=self.device),
                }, self.batch_size)

            def pid_action(self):
                state = self.drone.get_state()
                base_pos, base_rot = self.drone.get_world_poses()
                rotor_pos, rotor_rot = self.drone.rotors_view.get_world_poses(usd=False)
                directions = quat_axis(rotor_rot, 0)
                arms = rotor_pos - base_pos.unsqueeze(-2)
                mapping = torch.cat([directions, torch.cross(arms, directions, dim=-1)], -1).transpose(-1, -2)
                pos_l = state[0, 0, :3].cpu().tolist()
                vel_l = state[0, 0, 7:10].cpu().tolist()
                force = torch.tensor([[self.controller_pid.force(pos_l, vel_l, self.dt)]], device=self.device)
                force[..., 2] += (self.drone.masses[..., 0] * 9.81 - self.drone.volumes[..., 0] * 997 * 9.8)
                rot_err = torch.tensor([[attitude_error(base_rot[0, 0].cpu().tolist(), [1, 0, 0, 0])]], device=self.device)
                torque = -12.0 * rot_err - 5.0 * state[..., 10:13]
                wrench = torch.cat([force, torque], -1)
                thrust = (torch.linalg.pinv(mapping) @ wrench.unsqueeze(-1)).squeeze(-1).clamp(-40, 40)
                lo = torch.full_like(thrust, -1.0)
                hi = torch.ones_like(thrust)
                for _ in range(20):
                    cmd = 0.5 * (lo + hi)
                    rpm = torch.where(cmd > 0.075, 3659.9 * cmd + 345.21,
                                      torch.where(cmd < -0.075, 3494.4 * cmd - 433.50, torch.zeros_like(cmd))).clamp(-3900, 3900)
                    pred = self.drone.rotors.force_constants / 4.4e-7 * 9.81 * torch.where(
                        rpm > 0, 4.7368e-7 * rpm.square() - 1.9275e-4 * rpm + 0.084452,
                        -3.8442e-7 * rpm.square() - 1.6186e-4 * rpm - 0.039139,
                    )
                    lo = torch.where(pred < thrust, cmd, lo)
                    hi = torch.where(pred >= thrust, cmd, hi)
                return 0.5 * (lo + hi)

        cfg = configuration(1)
        cfg.task.env.max_episode_length = args.max_steps
        env = TextSceneNavEnv(cfg)
        report['contact_filter_count'] = len(env.contact_filters)

        actual_xyz = [start_3d]
        collision_events = []
        max_contact_n = 0.0
        reason = 'timeout'
        culverts = [g for g in layout.get('g1_placements', []) if g['asset_id'] == 'g1_culvert']
        inside_culvert_steps = 0

        sim_started = time.monotonic()
        for step in range(1, args.max_steps + 1):
            action = env.pid_action()
            env.step(TensorDict({'agents': {'action': action}}, env.batch_size))
            pos = env.drone.get_state()[0, 0, :3].cpu().tolist()
            if not all(math.isfinite(v) for v in pos):
                reason = 'non_finite_state'
                break
            actual_xyz.append([round(v, 4) for v in pos])
            if env.step_contact_force_n > max_contact_n:
                max_contact_n = env.step_contact_force_n
            if env.step_contact_force_n > 0.1:
                collision_events.append({
                    'step': step,
                    'time_s': round(step * env.dt, 3),
                    'force_n': round(env.step_contact_force_n, 3),
                    'object': env.step_contact_object,
                    'position_m': [round(v, 4) for v in pos],
                })
                reason = 'collision'
                break
            for c in culverts:
                fx0, fy0, fx1, fy1 = c['footprint_box_xy']
                if fx0 <= pos[0] <= fx1 and fy0 <= pos[1] <= fy1:
                    inside_culvert_steps += 1
            dist_goal = math.dist(pos, goal_3d)
            if dist_goal <= args.goal_tol:
                reason = 'goal_reached'
                break

        elapsed_sim_s = round((len(actual_xyz) - 1) * env.dt, 3)
        final_dist_m = round(math.dist(actual_xyz[-1], goal_3d), 4)
        report.update({
            'termination_reason': reason,
            'success': reason == 'goal_reached',
            'steps': len(actual_xyz) - 1,
            'elapsed_sim_s': elapsed_sim_s,
            'wall_sim_s': round(time.monotonic() - sim_started, 3),
            'final_position_m': actual_xyz[-1],
            'final_distance_to_goal_m': final_dist_m,
            'collision_count': len(collision_events),
            'max_contact_force_n': round(max_contact_n, 4),
            'collision_events': collision_events,
            'inside_culvert_steps': inside_culvert_steps,
            'culvert_traversed': inside_culvert_steps > 20 and reason == 'goal_reached',
        })

        traj_path = args.output / 'trajectory.json'
        traj_path.write_text(json.dumps({'planned_path_3d': path_3d, 'actual_xyz': actual_xyz}, indent=2) + '\n')
        png_path = args.output / 'physics_nav_trajectory.png'
        plot_trajectory(layout, path_3d, actual_xyz, report, png_path)
        report['trajectory_plot'] = str(png_path.resolve())
        report['trajectory_plot_sha256'] = hashlib.sha256(png_path.read_bytes()).hexdigest()
        report['checks_passed_before_close'] = True
        print(json.dumps({
            'termination_reason': reason,
            'success': report['success'],
            'elapsed_sim_s': elapsed_sim_s,
            'final_distance_to_goal_m': final_dist_m,
            'collision_count': len(collision_events),
            'inside_culvert_steps': inside_culvert_steps,
            'culvert_traversed': report['culvert_traversed'],
        }, indent=2), flush=True)
    except BaseException:
        report['traceback'] = traceback.format_exc()
        traceback.print_exc()
    finally:
        report['total_s'] = round(time.monotonic() - started, 3)
        report['close_requested'] = True
        report['status'] = 'checks_passed_pending_exit' if report.get('checks_passed_before_close') else 'failed'
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
        application.close()


if __name__ == '__main__':
    main()
