"""Optical/Acoustic dual-mesh utilities: fast NumPy voxel-clustering mesh decimation for sonar ray-tracing."""

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom


def collect_visual_triangles(stage, root_path='/Asset/Visual'):
    """Collect all visual mesh vertices (in /Asset local space) and triangle indices."""
    root_prim = stage.GetPrimAtPath(root_path)
    if not root_prim:
        raise ValueError(f'Missing visual root: {root_path}')

    all_pts = []
    all_tris = []
    offset = 0
    for prim in Usd.PrimRange(root_prim):
        if not prim.IsA(UsdGeom.Mesh):
            continue
        mesh = UsdGeom.Mesh(prim)
        pts = mesh.GetPointsAttr().Get()
        counts = mesh.GetFaceVertexCountsAttr().Get()
        indices = mesh.GetFaceVertexIndicesAttr().Get()
        if not pts or not counts or not indices:
            continue

        xform = UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        pts_np = np.array([list(xform.Transform(Gf.Vec3d(float(p[0]), float(p[1]), float(p[2])))) for p in pts], dtype=np.float64)
        all_pts.append(pts_np)

        # Fan-triangulate any polygon faces
        idx_pos = 0
        tris = []
        for c in counts:
            if c == 3:
                tris.append((indices[idx_pos] + offset, indices[idx_pos + 1] + offset, indices[idx_pos + 2] + offset))
            elif c > 3:
                v0 = indices[idx_pos] + offset
                for k in range(1, c - 1):
                    tris.append((v0, indices[idx_pos + k] + offset, indices[idx_pos + k + 1] + offset))
            idx_pos += c
        if tris:
            all_tris.append(np.asarray(tris, dtype=np.int32))
        offset += len(pts_np)

    if not all_pts or not all_tris:
        raise ValueError(f'No triangle geometry found under {root_path}')
    return np.vstack(all_pts), np.vstack(all_tris)


def _cluster_with_voxel(pts, tris, voxel_size):
    mn = pts.min(axis=0)
    keys = np.floor((pts - mn) / voxel_size).astype(np.int64)
    # Pack 3D integer keys into unique rows
    _, inv = np.unique(keys, axis=0, return_inverse=True)
    n_new = int(inv.max()) + 1

    # Average vertex positions per voxel
    new_pts = np.zeros((n_new, 3), dtype=np.float64)
    counts = np.bincount(inv, minlength=n_new).astype(np.float64)
    for axis in range(3):
        new_pts[:, axis] = np.bincount(inv, weights=pts[:, axis], minlength=n_new) / np.maximum(counts, 1.0)

    mapped = inv[tris]
    valid_mask = (mapped[:, 0] != mapped[:, 1]) & (mapped[:, 1] != mapped[:, 2]) & (mapped[:, 0] != mapped[:, 2])
    valid_tris = mapped[valid_mask]
    if len(valid_tris) == 0:
        return new_pts, valid_tris
    # Deduplicate identical triangles
    valid_tris = np.unique(valid_tris, axis=0)
    return new_pts, valid_tris


def compute_vertex_normals(pts, tris):
    v0 = pts[tris[:, 0]]
    v1 = pts[tris[:, 1]]
    v2 = pts[tris[:, 2]]
    face_n = np.cross(v1 - v0, v2 - v0)
    normals = np.zeros_like(pts, dtype=np.float64)
    for col in range(3):
        np.add.at(normals, tris[:, col], face_n)
    lens = np.linalg.norm(normals, axis=1, keepdims=True)
    normals = np.divide(normals, np.maximum(lens, 1e-12))
    # Fallback +Z for any zero-area isolated vertices
    zero_mask = (lens[:, 0] < 1e-12)
    normals[zero_mask] = [0.0, 0.0, 1.0]
    return normals


def decimate_mesh_voxel(pts, tris, target_triangles=10000, max_triangles=15000):
    """Decimate heavy meshes via adaptive voxel vertex-clustering while preserving 3D surface relief."""
    n_tris = len(tris)
    if n_tris <= max_triangles:
        return pts, tris

    extent = np.maximum(pts.max(axis=0) - pts.min(axis=0), 1e-4)
    diag = float(np.linalg.norm(extent))
    lo = diag / 600.0
    hi = diag / 8.0

    best_pts, best_tris = pts, tris
    best_err = abs(n_tris - target_triangles)

    for _ in range(12):
        mid = 0.5 * (lo + hi)
        c_pts, c_tris = _cluster_with_voxel(pts, tris, mid)
        cnt = len(c_tris)
        err = abs(cnt - target_triangles)
        if cnt > 0 and err < best_err:
            best_pts, best_tris, best_err = c_pts, c_tris, err
        if cnt > target_triangles:
            lo = mid  # need coarser voxels
        else:
            hi = mid  # need finer voxels

    return best_pts, best_tris


def write_acoustic_mesh(stage, pts, tris, reflectivity=0.65, mesh_path='/Asset/Acoustic/AcousticMesh'):
    """Write a clean, topology-validated acoustic proxy mesh under /Asset/Acoustic (purpose='proxy')."""
    acoustic_scope = UsdGeom.Scope.Define(stage, '/Asset/Acoustic').GetPrim()
    acoustic_scope.CreateAttribute('acoustic:status', Sdf.ValueTypeNames.String).Set('dual_mesh_ready')
    acoustic_scope.CreateAttribute('acoustic:reflectivity', Sdf.ValueTypeNames.Float).Set(float(reflectivity))
    acoustic_scope.CreateAttribute('acoustic:triangleCount', Sdf.ValueTypeNames.Int).Set(int(len(tris)))

    normals = compute_vertex_normals(pts, tris)
    mesh = UsdGeom.Mesh.Define(stage, mesh_path)
    usd_pts = [Gf.Vec3f(float(p[0]), float(p[1]), float(p[2])) for p in pts]
    usd_nrm = [Gf.Vec3f(float(n[0]), float(n[1]), float(n[2])) for n in normals]
    flat_idx = tris.reshape(-1).tolist()

    mesh.CreatePointsAttr(usd_pts)
    mesh.CreateFaceVertexCountsAttr([3] * len(tris))
    mesh.CreateFaceVertexIndicesAttr(flat_idx)
    mesh.CreateNormalsAttr(usd_nrm)
    mesh.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    mesh.CreateSubdivisionSchemeAttr('none')
    mesh.CreateExtentAttr(UsdGeom.PointBased.ComputeExtent(usd_pts))
    mesh.CreatePurposeAttr(UsdGeom.Tokens.proxy)

    valid, reason = UsdGeom.Mesh.ValidateTopology(flat_idx, [3] * len(tris), len(usd_pts))
    if not valid:
        raise ValueError(f'Invalid acoustic mesh topology: {reason}')
    return len(tris)
