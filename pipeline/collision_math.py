"""Pure-numpy geometry for the auto collision generator (no bpy import).

Port of ScarfaceMLO/auto_box_collider's C++ core (autocol_obb.cpp,
autocol_cluster.cpp) so it runs headless inside Blender with numpy:

- fit_aabb / fit_obb : AABB and area-weighted PCA OBB, with the same
  "use the AABB unless the OBB is at least 10% tighter" stability rule.
- fit_multi_obb     : normal-based region growing (~40 deg) to patches, then
  area-weighted K-means on patch centroids, then one AABB/OBB per cluster.
- loose parts       : connected components after welding coincident verts
  (replaces AutoCol's duplicate + remove-doubles + separate(type='LOOSE')).
"""
import math
from collections import deque

import numpy as np

WELD_DECIMALS = 4  # 1e-4 m lattice, same as AutoCol remove_doubles(0.0001)


def weld(verts, tris):
    """Merge duplicate verts on a 1e-4 lattice. Returns (uniq, tris)."""
    if len(verts) == 0 or len(tris) == 0:
        return np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64)
    key = np.round(np.asarray(verts, dtype=np.float64), WELD_DECIMALS)
    uniq, inverse = np.unique(key, axis=0, return_inverse=True)
    t = inverse[np.asarray(tris, dtype=np.int64)]
    good = (t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])
    return uniq, t[good]


def loose_parts(nverts, tris):
    """Connected components over the welded triangle mesh. Returns a list of
    triangle-index arrays, one per loose part. `nverts` must be the vertex
    count of the welded mesh `tris` indexes into."""
    n = int(nverts)
    t = np.asarray(tris, dtype=np.int64)
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for k in range(len(t)):
        a, b, c = int(t[k, 0]), int(t[k, 1]), int(t[k, 2])
        ra, rb, rc = find(a), find(b), find(c)
        if rb != ra:
            parent[rb] = ra
        rc = find(c)
        if rc != ra:
            parent[rc] = find(ra)
    roots = np.array([find(i) for i in range(n)], dtype=np.int64)
    tri_roots = roots[t[:, 0]]
    return [np.nonzero(tri_roots == r)[0] for r in np.unique(tri_roots)]


def tri_data(verts, tris):
    """Area, centroid and unit normal per triangle."""
    a = verts[tris[:, 0]]
    b = verts[tris[:, 1]]
    c = verts[tris[:, 2]]
    cross = np.cross(b - a, c - a)
    areas = 0.5 * np.linalg.norm(cross, axis=1)
    centroids = (a + b + c) / 3.0
    normals = np.zeros_like(cross)
    nz = areas > 1e-12
    normals[nz] = cross[nz] / (2.0 * areas[nz])[:, None]
    return areas, centroids, normals


def aabb(verts):
    lo = verts.min(axis=0)
    hi = verts.max(axis=0)
    return 0.5 * (lo + hi), 0.5 * (hi - lo), np.eye(3)


def obb(verts, tris, use_obb=True, min_gain=0.9):
    """Area-weighted PCA OBB; falls back to AABB unless the OBB volume is
    < min_gain * AABB volume (same stability rule as the DLL)."""
    if not use_obb or len(tris) < 1:
        return aabb(verts)
    areas, centroids, _ = tri_data(verts, tris)
    total = float(areas.sum())
    if total < 1e-12:
        return aabb(verts)
    mean = (centroids * areas[:, None]).sum(axis=0) / total
    used = np.unique(tris.reshape(-1))
    dv = verts[used] - mean
    cov = np.zeros((3, 3))
    for t in range(len(tris)):
        if areas[t] < 1e-12:
            continue
        w = areas[t] / 3.0
        for vi in tris[t]:
            du = dv[int(np.searchsorted(used, vi))]
            cov += w * np.outer(du, du)
    cov /= total
    evals, evecs = np.linalg.eigh(cov)
    order = np.argsort(-np.abs(evals))
    V = evecs[:, order]
    ax = V[:, 0] / np.linalg.norm(V[:, 0])
    ay = V[:, 1] / np.linalg.norm(V[:, 1])
    az = np.cross(ax, ay)
    az = az / np.linalg.norm(az)
    V = np.column_stack([ax, ay, az])
    proj = dv @ V
    lo = proj.min(axis=0)
    hi = proj.max(axis=0)
    lc = 0.5 * (lo + hi)
    center = mean + V @ lc
    half = 0.5 * (hi - lo)
    obb_vol = float(np.prod(half))
    alo = dv.min(axis=0)
    ahi = dv.max(axis=0)
    aabb_half = 0.5 * (ahi - alo)
    aabb_vol = float(np.prod(aabb_half))
    if obb_vol >= aabb_vol * min_gain:
        return mean + 0.5 * (alo + ahi), aabb_half, np.eye(3)
    return center, half, V


def fit_multi(verts, tris, K=6, use_obb=True, angle_deg=40.0):
    """Two-phase multi-box decomposition. Returns list of (center, half, R)
    with global coordinates (R's columns are the local axes)."""
    K = max(1, min(int(K), len(tris)))
    areas, centroids, normals = tri_data(verts, tris)
    cos_thresh = math.cos(math.radians(angle_deg))
    edge_map = {}
    for t in range(len(tris)):
        for e in range(3):
            a = int(tris[t, e])
            b = int(tris[t, (e + 1) % 3])
            key = (a, b) if a < b else (b, a)
            edge_map.setdefault(key, []).append(t)
    adj = [[] for _ in range(len(tris))]
    for ts in edge_map.values():
        for i in range(len(ts)):
            for j in range(i + 1, len(ts)):
                adj[ts[i]].append(ts[j])
                adj[ts[j]].append(ts[i])
    patch = np.full(len(tris), -1, dtype=np.int64)
    num_patches = 0
    for s in np.argsort(-areas):
        s = int(s)
        if patch[s] >= 0:
            continue
        pid = num_patches
        num_patches += 1
        patch[s] = pid
        rn = normals[s].copy()
        rw = float(areas[s])
        q = deque([s])
        while q:
            t = q.popleft()
            for nb in adj[t]:
                if patch[nb] >= 0:
                    continue
                if float(np.dot(normals[nb], rn)) > cos_thresh:
                    patch[nb] = pid
                    w = float(areas[nb])
                    rn = rn * rw + normals[nb] * w
                    nw = float(np.linalg.norm(rn))
                    if nw > 1e-12:
                        rn = rn / nw
                    rw += w
                    q.append(nb)
    pcen = np.zeros((num_patches, 3))
    parea = np.zeros(num_patches)
    for t in range(len(tris)):
        pid = int(patch[t])
        w = float(areas[t])
        pcen[pid] += centroids[t] * w
        parea[pid] += w
    for p in range(num_patches):
        if parea[p] > 1e-12:
            pcen[p] /= parea[p]
    return _kmeans_patches(verts, tris, patch, pcen, parea, K, use_obb)


def _kmeans_patches(verts, tris, patch, pcen, parea, K, use_obb):
    """Phase 2+3: area-weighted K-means on patch centroids, then one fit per
    cluster. Runs on the welded mesh."""
    num_patches = len(pcen)
    Kp = min(K, num_patches)
    means = np.zeros((Kp, 3))
    means[0] = pcen[int(np.argmax(parea))]
    for k in range(1, Kp):
        d2 = ((pcen[:, None, :] - means[None, :k, :]) ** 2).sum(axis=2)
        means[k] = pcen[int(np.argmax(d2.min(axis=1) * parea))]
    clabel = np.zeros(num_patches, dtype=np.int64)
    for _ in range(100):
        dist = ((pcen[:, None, :] - means[None, :, :]) ** 2).sum(axis=2)
        nl = dist.argmin(axis=1)
        if np.array_equal(nl, clabel):
            break
        clabel = nl
        for k in range(Kp):
            sel = clabel == k
            tot = float(parea[sel].sum())
            if tot > 1e-12:
                means[k] = (pcen[sel] * parea[sel, None]).sum(axis=0) / tot
    flabel = clabel[patch]
    out = []
    for k in range(Kp):
        sel = np.nonzero(flabel == k)[0]
        if len(sel) == 0:
            continue
        if use_obb:
            c, h, R = obb(verts, tris[sel], use_obb=True)
        else:
            verts_k = np.unique(tris[sel].reshape(-1))
            c, h, R = aabb(verts[verts_k])
        out.append((c, h, R))
    return out


def smart_cylinder(center, half, R, aspect=2.0, footprint_tol=1.3):
    """AutoCol's cylindrical heuristic: tall aspect ratio (>= aspect) and a
    near-square footprint (ratio <= footprint_tol) -> cylinder along the
    longest local axis. Returns (axis_index, radius, length) or None."""
    h = np.asarray(half, dtype=float)
    order = np.argsort(-h)
    h_idx = int(order[0])
    f1, f2 = int(order[1]), int(order[2])
    if h[f1] <= 1e-9 or h[f2] <= 1e-9:
        return None
    if h[f1] / h[f2] > footprint_tol:
        return None
    if h[h_idx] / max(h[f1], 1e-9) < aspect:
        return None
    return h_idx, 0.5 * (h[f1] + h[f2]), 2.0 * h[h_idx]
