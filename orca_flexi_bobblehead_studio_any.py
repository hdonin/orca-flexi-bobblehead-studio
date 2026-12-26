# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy", "manifold3d<4"]
# [tool.orcaslicer.plugin]
# name = "Orca Flexi & Bobblehead Studio"
# description = "100% offline 3D CSG studio powered by manifold3d & NumPy: turn any STL/3MF (or built-in starters) into Print-in-Place Articulated Flexi toys with hinged cuts, or split any figure into a Bobblehead with scaled head, spring cavities, compliant S-spring, helical coil spring, or metal spring sockets."
# author = "sevenlabs3d"
# version = "1.1.1"
# ///
"""
Orca Flexi & Bobblehead Studio — v1.1.1 (by sevenlabs3d)

100% Offline 3D CSG Articulated Print-in-Place Flexi Slicer & STL-to-Bobblehead Maker
for OrcaSlicer 2.5+. Powered by manifold3d + NumPy.
Zero network calls, zero external processes, 0 open edges, strictly Low risk.
"""
from __future__ import annotations

import base64
import io
import json
import math
import struct
import time
import xml.etree.ElementTree as ET
import copy  # noqa: F401 (preload for audit-hook-free runtime)
import encodings.cp437  # noqa: F401 (preload for audit-hook-free ZIP/3MF)
import xml.etree.ElementTree  # noqa: F401 (preload for audit-hook-free XML)
import zipfile
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    import orca  # type: ignore
except ImportError:
    orca = None  # type: ignore

import numpy as np

try:
    import manifold3d as m3d  # type: ignore
except ImportError:
    m3d = None  # type: ignore


class _MaxRectsRect:
    __slots__ = ("x", "y", "width", "height", "rid")
    def __init__(self, x: float, y: float, width: float, height: float, rid: Any = None) -> None:
        self.x = x
        self.y = y
        self.width = width
        self.height = height
        self.rid = rid


class _MaxRectsBin:
    """Pure-Python MaxRects-BSSF 2D bin packer (zero external deps)."""
    def __init__(self, width: float, height: float, rotation: bool = True) -> None:
        self.width = float(width)
        self.height = float(height)
        self.rotation = bool(rotation)
        self.free_rects: List[Tuple[float, float, float, float]] = [(0.0, 0.0, self.width, self.height)]
        self.used_rects: List[_MaxRectsRect] = []

    def _find_pos(self, rw: float, rh: float) -> Optional[Tuple[float, float, float, float, float, float]]:
        best = None
        best_short = float("inf")
        best_long = float("inf")
        for fx, fy, fw, fh in self.free_rects:
            if rw <= fw + 1e-6 and rh <= fh + 1e-6:
                ss = min(abs(fw - rw), abs(fh - rh))
                ls = max(abs(fw - rw), abs(fh - rh))
                if ss < best_short or (abs(ss - best_short) <= 1e-6 and ls < best_long):
                    best_short, best_long = ss, ls
                    best = (fx, fy, rw, rh, ss, ls)
            if self.rotation and abs(rw - rh) > 1e-6 and rh <= fw + 1e-6 and rw <= fh + 1e-6:
                ss = min(abs(fw - rh), abs(fh - rw))
                ls = max(abs(fw - rh), abs(fh - rw))
                if ss < best_short or (abs(ss - best_short) <= 1e-6 and ls < best_long):
                    best_short, best_long = ss, ls
                    best = (fx, fy, rh, rw, ss, ls)
        return best

    def insert(self, rw: float, rh: float, rid: Any = None) -> bool:
        pos = self._find_pos(float(rw), float(rh))
        if pos is None:
            return False
        px, py, pw, ph, _, _ = pos
        self.used_rects.append(_MaxRectsRect(px, py, pw, ph, rid))
        new_free: List[Tuple[float, float, float, float]] = []
        for fx, fy, fw, fh in self.free_rects:
            if px >= fx + fw - 1e-6 or px + pw <= fx + 1e-6 or py >= fy + fh - 1e-6 or py + ph <= fy + 1e-6:
                new_free.append((fx, fy, fw, fh))
                continue
            if px > fx + 1e-6:
                new_free.append((fx, fy, px - fx, fh))
            if px + pw < fx + fw - 1e-6:
                new_free.append((px + pw, fy, (fx + fw) - (px + pw), fh))
            if py > fy + 1e-6:
                new_free.append((fx, fy, fw, py - fy))
            if py + ph < fy + fh - 1e-6:
                new_free.append((fx, py + ph, fw, (fy + fh) - (py + ph)))
        pruned: List[Tuple[float, float, float, float]] = []
        for i, a in enumerate(new_free):
            ax, ay, aw, ah = a
            if aw <= 1e-6 or ah <= 1e-6:
                continue
            contained = False
            for j, b in enumerate(new_free):
                if i == j:
                    continue
                bx, by, bw, bh = b
                if ax >= bx - 1e-6 and ay >= by - 1e-6 and ax + aw <= bx + bw + 1e-6 and ay + ah <= by + bh + 1e-6:
                    if not (abs(ax - bx) <= 1e-6 and abs(ay - by) <= 1e-6 and abs(aw - bw) <= 1e-6 and abs(ah - bh) <= 1e-6 and i < j):
                        contained = True
                        break
            if not contained:
                pruned.append(a)
        self.free_rects = pruned
        return True

    def __iter__(self):
        return iter(self.used_rects)


class _MaxRectsPacker:
    """Built-in pure-Python MaxRects-BSSF 2D plate nesting engine."""
    def __init__(self, rotation: bool = True) -> None:
        self._rotation = bool(rotation)
        self._rects: List[Tuple[float, float, Any]] = []
        self._bins: List[_MaxRectsBin] = []

    def add_rect(self, width: float, height: float, rid: Any = None) -> None:
        self._rects.append((float(width), float(height), rid))

    def add_bin(self, width: float, height: float, count: int = 1) -> None:
        for _ in range(max(1, int(count))):
            self._bins.append(_MaxRectsBin(float(width), float(height), rotation=self._rotation))

    def pack(self) -> None:
        ordered = sorted(self._rects, key=lambda r: max(r[0], r[1]) * min(r[0], r[1]), reverse=True)
        for rw, rh, rid in ordered:
            for abin in self._bins:
                if abin.insert(rw, rh, rid):
                    break

    def rect_list(self) -> List[Tuple[int, float, float, float, float, Any]]:
        out: List[Tuple[int, float, float, float, float, Any]] = []
        for b_idx, abin in enumerate(self._bins):
            for r in abin.used_rects:
                out.append((b_idx, r.x, r.y, r.width, r.height, r.rid))
        return out

    def __iter__(self):
        return iter([b for b in self._bins if b.used_rects])


def _builtin_new_packer(rotation: bool = True) -> _MaxRectsPacker:
    return _MaxRectsPacker(rotation=rotation)

_rp_new_packer = _builtin_new_packer

PLUGIN_VERSION = "1.1.1"
PLUGIN_NAME = "Orca Flexi & Bobblehead Studio"
PLUGIN_AUTHOR = "sevenlabs3d"
MAX_POLY_WARN = 250_000


# =============================================================================
# 1. Core Watertight Mesh Container, STL/3MF I/O & Pre-Check Guardrails
# =============================================================================
class MeshData:
    """Watertight triangle mesh container (verts: float32 (N,3), tris: int32 (M,3))."""

    def __init__(self, verts: Any = None, tris: Any = None) -> None:
        if verts is None or len(verts) == 0 or tris is None or len(tris) == 0:
            self.verts = np.zeros((0, 3), dtype=np.float32)
            self.tris = np.zeros((0, 3), dtype=np.int32)
        else:
            self.verts = np.asarray(verts, dtype=np.float32).reshape(-1, 3)
            self.tris = np.asarray(tris, dtype=np.int32).reshape(-1, 3)

    def copy(self) -> "MeshData":
        return MeshData(self.verts.copy(), self.tris.copy())

    def is_empty(self) -> bool:
        return len(self.verts) == 0 or len(self.tris) == 0

    def bounds(self) -> Tuple[np.ndarray, np.ndarray]:
        if self.is_empty():
            z = np.zeros(3, dtype=np.float32)
            return z, z
        return self.verts.min(axis=0), self.verts.max(axis=0)

    def size(self) -> Tuple[float, float, float]:
        mn, mx = self.bounds()
        d = mx - mn
        return float(d[0]), float(d[1]), float(d[2])

    def translate(self, dx: float, dy: float, dz: float) -> "MeshData":
        if self.is_empty():
            return self
        v = self.verts.copy()
        v[:, 0] += float(dx)
        v[:, 1] += float(dy)
        v[:, 2] += float(dz)
        return MeshData(v, self.tris.copy())

    def scale_about_center(self, sx: float, sy: float, sz: float) -> "MeshData":
        if self.is_empty():
            return self
        mn, mx = self.bounds()
        c = 0.5 * (mn + mx)
        v = self.verts.copy()
        v[:, 0] = c[0] + (v[:, 0] - c[0]) * float(sx)
        v[:, 1] = c[1] + (v[:, 1] - c[1]) * float(sy)
        v[:, 2] = c[2] + (v[:, 2] - c[2]) * float(sz)
        return MeshData(v, self.tris.copy())

    def drop_to_bed(self, center_xy: bool = False) -> "MeshData":
        if self.is_empty():
            return self
        mn, mx = self.bounds()
        dx = -0.5 * float(mn[0] + mx[0]) if center_xy else 0.0
        dy = -0.5 * float(mn[1] + mx[1]) if center_xy else 0.0
        dz = -float(mn[2])
        return self.translate(dx, dy, dz)

    def weld(self, tol: float = 1e-4) -> "MeshData":
        if self.is_empty():
            return self
        inv = 1.0 / max(1e-6, float(tol))
        q = np.round(self.verts * inv).astype(np.int64)
        _, uniq_idx, inv_idx = np.unique(q, axis=0, return_index=True, return_inverse=True)
        new_verts = self.verts[uniq_idx]
        new_tris = inv_idx[self.tris].astype(np.int32)
        keep = (new_tris[:, 0] != new_tris[:, 1]) & (new_tris[:, 1] != new_tris[:, 2]) & (new_tris[:, 2] != new_tris[:, 0])
        return MeshData(new_verts, new_tris[keep])

    def count_shells(self) -> int:
        """Count disconnected 3D shells via Union-Find (detects floating severed tips/fragments)."""
        n = len(self.verts)
        if n == 0 or len(self.tris) == 0:
            return 0
        # Fast spatial weld to avoid duplicate-vertex false splits
        q = np.round(self.verts * 200.0).astype(np.int64)
        _, inv = np.unique(q, axis=0, return_inverse=True)
        nu = int(inv.max()) + 1
        parent = list(range(nu))

        def _find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        ft = inv[self.tris]
        for a, b, c in ft.tolist():
            ra, rb, rc = _find(a), _find(b), _find(c)
            if ra != rb:
                parent[rb] = ra
            if ra != rc:
                parent[rc] = ra
        roots = {_find(i) for i in range(nu)}
        return len(roots)

    def count_open_edges(self) -> int:
        if self.is_empty():
            return 0
        t = self.tris
        e0 = np.stack([t[:, 0], t[:, 1]], axis=1)
        e1 = np.stack([t[:, 1], t[:, 2]], axis=1)
        e2 = np.stack([t[:, 2], t[:, 0]], axis=1)
        edges = np.concatenate([e0, e1, e2], axis=0)
        edges = np.sort(edges, axis=1)
        _, counts = np.unique(edges, axis=0, return_counts=True)
        return int(np.sum((counts % 2) != 0))

    def volume_cm3(self) -> float:
        if self.is_empty():
            return 0.0
        v0 = self.verts[self.tris[:, 0]].astype(np.float64)
        v1 = self.verts[self.tris[:, 1]].astype(np.float64)
        v2 = self.verts[self.tris[:, 2]].astype(np.float64)
        vol_mm3 = abs(float(np.sum(np.einsum("ij,ij->i", v0, np.cross(v1, v2)))) / 6.0)
        return round(vol_mm3 / 1000.0, 2)

    @staticmethod
    def merge(meshes: Sequence["MeshData"]) -> "MeshData":
        vs: List[np.ndarray] = []
        ts: List[np.ndarray] = []
        off = 0
        for m in meshes:
            if m is None or m.is_empty():
                continue
            vs.append(m.verts)
            ts.append(m.tris + off)
            off += len(m.verts)
        if not vs:
            return MeshData()
        return MeshData(np.vstack(vs), np.vstack(ts))

    def side_profile_points(self, axis: str = "x", bins: int = 44) -> Dict[str, Any]:
        """Compute lightweight 2D side-view silhouette envelopes for BOTH X-Z and Y-Z views."""
        if self.is_empty():
            return {"axis": axis, "size": [0, 0, 0], "slices": [], "slices_x": [], "slices_y": []}
        mn, mx = self.bounds()
        sx, sy, sz = float(mx[0] - mn[0]), float(mx[1] - mn[1]), float(mx[2] - mn[2])
        z = self.verts[:, 2] - mn[2]
        nb = max(12, min(80, int(bins)))

        def _bin_axis(col: int, span: float) -> List[List[float]]:
            u = self.verts[:, col] - mn[col]
            edges = np.linspace(0.0, max(1e-3, span), nb + 1)
            out: List[List[float]] = []
            for i in range(nb):
                mask = (u >= edges[i]) & (u <= edges[i + 1])
                if np.any(mask):
                    out.append([
                        round(float(0.5 * (edges[i] + edges[i + 1])), 2),
                        round(float(z[mask].min()), 2),
                        round(float(z[mask].max()), 2),
                    ])
            return out

        sx_list = _bin_axis(0, sx)
        sy_list = _bin_axis(1, sy)
        return {
            "axis": axis,
            "size": [round(sx, 1), round(sy, 1), round(sz, 1)],
            "slices": sx_list if axis == "x" else sy_list,
            "slices_x": sx_list,
            "slices_y": sy_list,
        }

    def preview_3d_bundle(self, bins: int = 64, max_tris: int = 1400) -> Dict[str, Any]:
        """
        Build real 3D shaded preview mesh (exact if <= max_tris, or fast pure-NumPy
        voxel vertex clustering for high-poly STLs) + dense X/Y/Z cross-section profiles
        for instant 60 FPS printability warnings while dragging cut planes.
        """
        if self.is_empty():
            return {"size": [0, 0, 0], "mesh3d": {"v": [], "f": []}, "profiles": {"x": [], "y": [], "z": []}}
        mn, mx = self.bounds()
        sx, sy, sz = float(mx[0] - mn[0]), float(mx[1] - mn[1]), float(mx[2] - mn[2])
        cx, cy, cz = 0.5 * float(mn[0] + mx[0]), 0.5 * float(mn[1] + mx[1]), 0.5 * float(mn[2] + mx[2])

        # Real 3D preview triangles centered at origin
        v_src = self.verts
        t_src = self.tris
        if len(t_src) <= max_tris:
            v_out = v_src - np.array([cx, cy, cz], dtype=np.float64)
            f_out = t_src
        else:
            # Fast pure-NumPy adaptive voxel vertex clustering + triangle deduplication -> 100% SOLID preview!
            max_dim = max(sx, sy, sz, 1e-3)
            v_out = np.zeros((0, 3), dtype=np.float64)
            f_out = np.zeros((0, 3), dtype=np.int32)
            for grid_res in (22, 18, 15, 12):
                step = max_dim / float(grid_res)
                q = np.floor((v_src - mn) / step).astype(np.int64)
                keys = q[:, 0] * 1000000 + q[:, 1] * 1000 + q[:, 2]
                uniq_keys, inv = np.unique(keys, return_inverse=True)
                n_u = len(uniq_keys)
                ft = inv[t_src]
                valid = (ft[:, 0] != ft[:, 1]) & (ft[:, 1] != ft[:, 2]) & (ft[:, 2] != ft[:, 0])
                ft = ft[valid]
                if len(ft) == 0:
                    continue
                ft_sorted = np.sort(ft, axis=1)
                _, uniq_idx = np.unique(ft_sorted, axis=0, return_index=True)
                ft = ft[uniq_idx]
                if len(ft) <= max_tris * 1.45 or grid_res == 12:
                    counts = np.bincount(inv, minlength=n_u).astype(np.float64)
                    v_avg = np.zeros((n_u, 3), dtype=np.float64)
                    for c_i in range(3):
                        v_avg[:, c_i] = np.bincount(inv, weights=v_src[:, c_i], minlength=n_u) / np.maximum(1.0, counts)
                    v_out = v_avg - np.array([cx, cy, cz], dtype=np.float64)
                    f_out = ft
                    break

        v_list = [[round(float(p[0]), 1), round(float(p[1]), 1), round(float(p[2]), 1)] for p in v_out]
        f_list = [[int(f[0]), int(f[1]), int(f[2])] for f in f_out]

        # Dense 3-axis cross-section profiles:
        # [u_mm, o1_min, o1_max, o2_min, o2_max, n_islands, center_solid]
        # Detects disconnected floating pieces (arms/ears/legs) & center air gaps in real time!
        nb = max(16, min(80, int(bins)))
        profiles: Dict[str, List[List[float]]] = {}
        axis_map = [("x", 0, 1, 2, sx, sy, sz), ("y", 1, 0, 2, sy, sx, sz), ("z", 2, 0, 1, sz, sx, sy)]

        # Exact straddling-triangle cross-section rasterizer + exterior flood-fill:
        # Works identically on 12-tri boxes AND 931k-tri organic sculpts!
        # Use preview faces (<= 2,200 tris) when mesh is huge so profiling stays < 25 ms.
        if len(t_src) <= 6000:
            pv_arr = v_src - mn
            pf_arr = t_src
        else:
            pv_arr = v_out + np.array([cx - mn[0], cy - mn[1], cz - mn[2]], dtype=np.float64)
            pf_arr = f_out

        def _raster_slice_islands(u_val: float, u_c: int, o1_c: int, o2_c: int, s1: float, s2: float) -> Optional[List[float]]:
            tv = pv_arr[pf_arr]  # (T, 3, 3)
            tu = tv[:, :, u_c]
            t_min = tu.min(axis=1)
            t_max = tu.max(axis=1)
            hit = (t_min <= u_val) & (t_max >= u_val) & (t_max > t_min + 1e-6)
            if not np.any(hit):
                return None
            htv = tv[hit]
            # Collect exact edge-plane intersection segments for every straddling triangle
            seg_pts: List[Tuple[float, float]] = []
            segs_2d: List[Tuple[float, float, float, float]] = []
            for tri in htv:
                pts = []
                for e0, e1 in ((0, 1), (1, 2), (2, 0)):
                    ua, ub = float(tri[e0, u_c]), float(tri[e1, u_c])
                    if (ua <= u_val <= ub) or (ub <= u_val <= ua):
                        du = ub - ua
                        if abs(du) > 1e-7:
                            t = (u_val - ua) / du
                            if 0.0 <= t <= 1.0:
                                p1 = float(tri[e0, o1_c] + t * (tri[e1, o1_c] - tri[e0, o1_c]))
                                p2 = float(tri[e0, o2_c] + t * (tri[e1, o2_c] - tri[e0, o2_c]))
                                pts.append((p1, p2))
                if len(pts) >= 2:
                    segs_2d.append((pts[0][0], pts[0][1], pts[1][0], pts[1][1]))
                    seg_pts.append(pts[0])
                    seg_pts.append(pts[1])
            if not seg_pts:
                return None
            arr_p = np.asarray(seg_pts, dtype=np.float64)
            lo1, hi1 = float(arr_p[:, 0].min()), float(arr_p[:, 0].max())
            lo2, hi2 = float(arr_p[:, 1].min()), float(arr_p[:, 1].max())
            w1, w2 = max(1e-3, hi1 - lo1), max(1e-3, hi2 - lo2)

            # Rasterize boundary segments on padded 26x26 grid, flood-fill exterior air -> solid islands!
            G = 24
            pad = 1
            grid = np.zeros((G + 2 * pad, G + 2 * pad), dtype=np.uint8)
            for x0, y0, x1, y1 in segs_2d:
                gx0 = (x0 - lo1) / w1 * (G - 1) + pad
                gy0 = (y0 - lo2) / w2 * (G - 1) + pad
                gx1 = (x1 - lo1) / w1 * (G - 1) + pad
                gy1 = (y1 - lo2) / w2 * (G - 1) + pad
                steps = max(2, int(math.ceil(math.hypot(gx1 - gx0, gy1 - gy0) * 1.5)))
                for k in range(steps + 1):
                    f = k / float(steps)
                    ix = int(round(gx0 + f * (gx1 - gx0)))
                    iy = int(round(gy0 + f * (gy1 - gy0)))
                    if 0 <= ix < G + 2 * pad and 0 <= iy < G + 2 * pad:
                        grid[ix, iy] = 1

            # Exterior BFS from border (0, 0) using 4-connectivity so diagonal walls stay sealed
            H = G + 2 * pad
            ext = np.zeros((H, H), dtype=np.uint8)
            stack = [(0, 0)]
            ext[0, 0] = 1
            while stack:
                px, py = stack.pop()
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = px + dx, py + dy
                    if 0 <= nx < H and 0 <= ny < H and not ext[nx, ny] and not grid[nx, ny]:
                        ext[nx, ny] = 1
                        stack.append((nx, ny))
            solid = (ext == 0)
            mid_i = H // 2
            center_solid = 1 if bool(solid[mid_i, mid_i]) else 0

            # Count 8-connected solid islands (ignore tiny 1-pixel noise)
            vis = np.zeros((H, H), dtype=np.uint8)
            islands = 0
            for ix in range(H):
                for iy in range(H):
                    if solid[ix, iy] and not vis[ix, iy]:
                        st = [(ix, iy)]
                        vis[ix, iy] = 1
                        cnt = 0
                        while st:
                            px, py = st.pop()
                            cnt += 1
                            for dx in (-1, 0, 1):
                                for dy in (-1, 0, 1):
                                    nx, ny = px + dx, py + dy
                                    if 0 <= nx < H and 0 <= ny < H and solid[nx, ny] and not vis[nx, ny]:
                                        vis[nx, ny] = 1
                                        st.append((nx, ny))
                        if cnt >= 2:
                            islands += 1
            return [round(u_val, 2), round(lo1, 2), round(hi1, 2), round(lo2, 2), round(hi2, 2), max(1, islands), center_solid]

        nb = max(16, min(48, int(bins)))
        for aname, u_c, o1_c, o2_c, span, s1, s2 in axis_map:
            plist: List[List[float]] = []
            for u_val in np.linspace(span * 0.03, span * 0.97, nb).tolist():
                row = _raster_slice_islands(float(u_val), u_c, o1_c, o2_c, s1, s2)
                if row is not None:
                    plist.append(row)
            profiles[aname] = plist

        return {
            "size": [round(sx, 1), round(sy, 1), round(sz, 1)],
            "mesh3d": {"v": v_list, "f": f_list},
            "profiles": profiles,
        }


class MeshIO:
    """100% offline Binary/ASCII STL + .3MF reader & multi-part .3MF / binary .STL exporter."""

    @staticmethod
    def load_stl_bytes(raw: bytes) -> MeshData:
        if len(raw) < 84:
            raise ValueError("STL file is too short.")
        n_tris = struct.unpack_from("<I", raw, 80)[0]
        expected_bin = 84 + n_tris * 50
        if expected_bin == len(raw) and n_tris > 0:
            dt = np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("attr", "<u2")])
            arr = np.frombuffer(raw, dtype=dt, count=n_tris, offset=84)
            verts = arr["v"].reshape(-1, 3).astype(np.float32)
            tris = np.arange(len(verts), dtype=np.int32).reshape(-1, 3)
            return MeshData(verts, tris).weld(1e-4)
        # ASCII STL fallback
        text = raw.decode("utf-8", errors="ignore")
        vlist: List[Tuple[float, float, float]] = []
        for line in text.splitlines():
            s = line.strip()
            if s.startswith("vertex "):
                parts = s.split()
                if len(parts) >= 4:
                    vlist.append((float(parts[1]), float(parts[2]), float(parts[3])))
        n_v = (len(vlist) // 3) * 3
        if n_v < 3:
            raise ValueError("No valid triangles found in STL.")
        verts = np.asarray(vlist[:n_v], dtype=np.float32)
        tris = np.arange(n_v, dtype=np.int32).reshape(-1, 3)
        return MeshData(verts, tris).weld(1e-4)

    @staticmethod
    def load_3mf_bytes(raw: bytes) -> MeshData:
        meshes: List[MeshData] = []
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            model_names = [n for n in zf.namelist() if n.lower().endswith(".model")]
            if not model_names:
                raise ValueError("No .model entry found in .3MF archive.")
            for mname in model_names:
                root = ET.fromstring(zf.read(mname))
                for elem in root.iter():
                    if elem.tag.endswith("}mesh") or elem.tag == "mesh":
                        vs: List[Tuple[float, float, float]] = []
                        ts: List[Tuple[int, int, int]] = []
                        for child in elem:
                            if child.tag.endswith("}vertices") or child.tag == "vertices":
                                for v in child:
                                    vs.append((float(v.attrib["x"]), float(v.attrib["y"]), float(v.attrib["z"])))
                            elif child.tag.endswith("}triangles") or child.tag == "triangles":
                                for t in child:
                                    ts.append((int(t.attrib["v1"]), int(t.attrib["v2"]), int(t.attrib["v3"])))
                        if vs and ts:
                            meshes.append(MeshData(vs, ts))
        if not meshes:
            raise ValueError("No mesh geometry found in .3MF.")
        return MeshData.merge(meshes).weld(1e-4)

    @staticmethod
    def load_any_bytes(raw: bytes, filename: str = "model.stl") -> Tuple[MeshData, Dict[str, Any]]:
        fn = (filename or "model.stl").lower()
        if fn.endswith(".3mf") or raw[:2] == b"PK":
            mesh = MeshIO.load_3mf_bytes(raw)
        else:
            mesh = MeshIO.load_stl_bytes(raw)
        mesh = mesh.drop_to_bed(center_xy=True)
        oe = mesh.count_open_edges()
        nt = len(mesh.tris)
        warnings: List[str] = []
        if nt > MAX_POLY_WARN:
            warnings.append(
                f"High-poly mesh ({nt:,} triangles > 250k). Consider right-clicking in OrcaSlicer -> Simplify model for faster CSG."
            )
        if oe > 0:
            warnings.append(
                f"Mesh has {oe} open/non-manifold edges. If CSG fails, right-click the model in OrcaSlicer -> Fix model first."
            )
        sx, sy, sz = mesh.size()
        info = {
            "triangles": nt,
            "vertices": len(mesh.verts),
            "open_edges": oe,
            "size": [round(sx, 1), round(sy, 1), round(sz, 1)],
            "warnings": warnings,
        }
        return mesh, info

    @staticmethod
    def export_binary_stl(mesh: MeshData, header_label: str = "Orca Flexi & Bobblehead Studio v1.1.1") -> bytes:
        hdr = header_label.encode("ascii", errors="ignore")[:80].ljust(80, b"\x00")
        n = len(mesh.tris)
        if n == 0:
            return hdr + struct.pack("<I", 0)
        v0 = mesh.verts[mesh.tris[:, 0]]
        v1 = mesh.verts[mesh.tris[:, 1]]
        v2 = mesh.verts[mesh.tris[:, 2]]
        norms = np.cross(v1 - v0, v2 - v0)
        lens = np.linalg.norm(norms, axis=1, keepdims=True)
        lens = np.where(lens < 1e-12, 1.0, lens)
        norms = (norms / lens).astype(np.float32)
        dt = np.dtype([("n", "<f4", 3), ("v0", "<f4", 3), ("v1", "<f4", 3), ("v2", "<f4", 3), ("attr", "<u2")])
        buf = np.empty(n, dtype=dt)
        buf["n"] = norms
        buf["v0"] = v0
        buf["v1"] = v1
        buf["v2"] = v2
        buf["attr"] = 0
        return hdr + struct.pack("<I", n) + buf.tobytes()

    @staticmethod
    def _live_bed_center() -> Optional[Tuple[float, float]]:
        """Read active OrcaSlicer build-plate center from printable_area if available."""
        if not orca or not hasattr(orca, "host") or not hasattr(orca.host, "preset_bundle"):
            return None
        try:
            bundle = orca.host.preset_bundle()
            if not bundle or not hasattr(bundle, "full_config_value"):
                return None
            pa = bundle.full_config_value("printable_area")
            pts: List[Tuple[float, float]] = []
            if isinstance(pa, (list, tuple)):
                for item in pa:
                    s = str(item).strip()
                    if "x" in s.lower():
                        xs, ys = s.lower().split("x", 1)
                        pts.append((float(xs), float(ys)))
            elif isinstance(pa, str) and "x" in pa.lower():
                for tok in pa.replace(";", ",").split(","):
                    tok = tok.strip()
                    if "x" in tok.lower():
                        xs, ys = tok.lower().split("x", 1)
                        pts.append((float(xs), float(ys)))
            if pts:
                xs_all = [pt[0] for pt in pts]
                ys_all = [pt[1] for pt in pts]
                return ((min(xs_all) + max(xs_all)) * 0.5, (min(ys_all) + max(ys_all)) * 0.5)
        except Exception:
            pass
        return None

    @staticmethod
    def export_3mf(
        named_parts: Sequence[Tuple[str, MeshData, Tuple[float, float, float]]],
        title: str = "FlexiBobblehead",
        as_assembly: bool = False,
    ) -> bytes:
        """Export multi-object watertight .3MF with Metadata/model_settings.config and live build-plate centering."""
        lines: List[str] = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">',
            f'  <metadata name="Title">{title.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")}</metadata>',
            f'  <metadata name="Application">{(PLUGIN_NAME + " v" + PLUGIN_VERSION + " by " + PLUGIN_AUTHOR).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")}</metadata>',
            "  <resources>",
        ]
        build_refs: List[Tuple[int, str, float, float, float]] = []
        min_xs: List[float] = []
        max_xs: List[float] = []
        min_ys: List[float] = []
        max_ys: List[float] = []
        oid = 1
        for pname, mesh, (ox, oy, oz) in named_parts:
            if mesh is None or mesh.is_empty():
                continue
            safe_name = "".join(c if c.isalnum() or c in "_- " else "_" for c in str(pname))[:64] or f"Part_{oid}"
            bmin, bmax = mesh.bounds()
            min_xs.append(float(bmin[0]) + ox)
            max_xs.append(float(bmax[0]) + ox)
            min_ys.append(float(bmin[1]) + oy)
            max_ys.append(float(bmax[1]) + oy)
            lines.append(f'    <object id="{oid}" name="{safe_name}" type="model">')
            lines.append("      <mesh>")
            lines.append("        <vertices>")
            for vx, vy, vz in mesh.verts.tolist():
                lines.append(f'          <vertex x="{vx:.4f}" y="{vy:.4f}" z="{vz:.4f}"/>')
            lines.append("        </vertices>")
            lines.append("        <triangles>")
            _mv = np.asarray(mesh.verts, dtype=np.float64)
            _mt = np.asarray(mesh.tris, dtype=np.int64)
            if len(_mt) and float(np.sum(np.einsum("ij,ij->i", _mv[_mt[:, 0]], np.cross(_mv[_mt[:, 1]], _mv[_mt[:, 2]])))) < 0.0:
                _mt = _mt[:, [0, 2, 1]]
            for a, b, c in _mt.tolist():
                lines.append(f'          <triangle v1="{a}" v2="{b}" v3="{c}"/>')
            lines.append("        </triangles>")
            lines.append("      </mesh>")
            lines.append("    </object>")
            build_refs.append((oid, safe_name, ox, oy, oz))
            oid += 1

        bed_center = MeshIO._live_bed_center()
        dx_bed, dy_bed = 0.0, 0.0
        if bed_center is not None and min_xs:
            mid_x = (min(min_xs) + max(max_xs)) * 0.5
            mid_y = (min(min_ys) + max(max_ys)) * 0.5
            dx_bed = bed_center[0] - mid_x
            dy_bed = bed_center[1] - mid_y

        ms_lines: List[str] = ['<?xml version="1.0" encoding="UTF-8"?>', "<config>"]
        if as_assembly and len(build_refs) > 1:
            asm_id = oid
            safe_title = "".join(c if c.isalnum() or c in "_- " else "_" for c in str(title))[:64] or "FlexiAssembly"
            lines.append(f'    <object id="{asm_id}" name="{safe_title}" type="model">')
            lines.append("      <components>")
            for cid, _sname, ox, oy, oz in build_refs:
                lines.append(f'        <component objectid="{cid}" transform="1 0 0 0 1 0 0 0 1 {ox:.4f} {oy:.4f} {oz:.4f}"/>')
            lines.append("      </components>")
            lines.append("    </object>")
            lines.append("  </resources>")
            lines.append("  <build>")
            lines.append(f'    <item objectid="{asm_id}" transform="1 0 0 0 1 0 0 0 1 {dx_bed:.4f} {dy_bed:.4f} 0"/>')
            lines.append("  </build>")
            ms_lines.append(f'  <object id="{asm_id}">')
            ms_lines.append(f'    <metadata key="name" value="{safe_title}"/>')
            ms_lines.append('    <metadata key="extruder" value="1"/>')
            for cid, sname, _ox, _oy, _oz in build_refs:
                ms_lines.append(f'    <part id="{cid}" subtype="normal_part">')
                ms_lines.append(f'      <metadata key="name" value="{sname}"/>')
                ms_lines.append('      <metadata key="extruder" value="1"/>')
                ms_lines.append("    </part>")
            ms_lines.append("  </object>")
        else:
            lines.append("  </resources>")
            lines.append("  <build>")
            for cid, sname, ox, oy, oz in build_refs:
                lines.append(f'    <item objectid="{cid}" transform="1 0 0 0 1 0 0 0 1 {ox + dx_bed:.4f} {oy + dy_bed:.4f} {oz:.4f}"/>')
                ms_lines.append(f'  <object id="{cid}">')
                ms_lines.append(f'    <metadata key="name" value="{sname}"/>')
                ms_lines.append('    <metadata key="extruder" value="1"/>')
                ms_lines.append("  </object>")
            lines.append("  </build>")
        lines.append("</model>")
        ms_lines.append("</config>")
        model_xml = "\n".join(lines).encode("utf-8")
        ms_xml = "\n".join(ms_lines).encode("utf-8")

        content_types = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
            '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
            '  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
            '  <Default Extension="config" ContentType="text/xml"/>\n'
            "</Types>\n"
        ).encode("utf-8")
        rels = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
            '  <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
            "</Relationships>\n"
        ).encode("utf-8")

        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types)
            zf.writestr("_rels/.rels", rels)
            zf.writestr("3D/3dmodel.model", model_xml)
            zf.writestr("Metadata/model_settings.config", ms_xml)
        return out.getvalue()


# =============================================================================
# 2. Pure Watertight 3D Primitive Builders (0 Open Edges Guaranteed)
# =============================================================================
class Primitives:
    """Mathematically watertight 3D primitives for mechanisms, springs & built-in starters."""

    @staticmethod
    def box(x0: float, y0: float, z0: float, x1: float, y1: float, z1: float) -> MeshData:
        if x1 < x0:
            x0, x1 = x1, x0
        if y1 < y0:
            y0, y1 = y1, y0
        if z1 < z0:
            z0, z1 = z1, z0
        v = np.array([
            [x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
            [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1],
        ], dtype=np.float32)
        t = np.array([
            [0, 2, 1], [0, 3, 2],  # bottom (-Z)
            [4, 5, 6], [4, 6, 7],  # top (+Z)
            [0, 1, 5], [0, 5, 4],  # front (-Y)
            [2, 3, 7], [2, 7, 6],  # back (+Y)
            [0, 4, 7], [0, 7, 3],  # left (-X)
            [1, 2, 6], [1, 6, 5],  # right (+X)
        ], dtype=np.int32)
        return MeshData(v, t)

    @staticmethod
    def cylinder_z(cx: float, cy: float, z0: float, z1: float, r_bot: float, r_top: Optional[float] = None, segs: int = 32) -> MeshData:
        if r_top is None:
            r_top = r_bot
        n = max(8, int(segs))
        angs = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
        ca, sa = np.cos(angs), np.sin(angs)
        verts: List[Tuple[float, float, float]] = [(cx, cy, z0), (cx, cy, z1)]
        for k in range(n):
            verts.append((cx + r_bot * float(ca[k]), cy + r_bot * float(sa[k]), z0))
        for k in range(n):
            verts.append((cx + r_top * float(ca[k]), cy + r_top * float(sa[k]), z1))
        tris: List[Tuple[int, int, int]] = []
        b0 = 2
        t0 = 2 + n
        for k in range(n):
            kn = (k + 1) % n
            tris.append((0, b0 + kn, b0 + k))
            tris.append((1, t0 + k, t0 + kn))
            tris.append((b0 + k, b0 + kn, t0 + kn))
            tris.append((b0 + k, t0 + kn, t0 + k))
        return MeshData(verts, tris)

    @staticmethod
    def cylinder_y(cx: float, cz: float, y0: float, y1: float, r: float, segs: int = 24) -> MeshData:
        m = Primitives.cylinder_z(0.0, 0.0, y0, y1, r, r, segs)
        v = m.verts.copy()
        # Map (x, y, z) -> (cx + x, z, cz - y) (det = +1 preserves outward normals)
        nv = np.empty_like(v)
        nv[:, 0] = cx + v[:, 0]
        nv[:, 1] = v[:, 2]
        nv[:, 2] = cz - v[:, 1]
        return MeshData(nv, m.tris)

    @staticmethod
    def cylinder_x(cy: float, cz: float, x0: float, x1: float, r: float, segs: int = 24) -> MeshData:
        m = Primitives.cylinder_z(0.0, 0.0, x0, x1, r, r, segs)
        v = m.verts.copy()
        # Map (x, y, z) -> (z, cy + y, cz - x) (det = +1 preserves outward normals)
        nv = np.empty_like(v)
        nv[:, 0] = v[:, 2]
        nv[:, 1] = cy + v[:, 1]
        nv[:, 2] = cz - v[:, 0]
        return MeshData(nv, m.tris)

    @staticmethod
    def sphere(cx: float, cy: float, cz: float, r: float, lat_segs: int = 10, lon_segs: int = 14) -> MeshData:
        """Watertight UV sphere (0 open edges) for Ball-in-Socket multi-axis flexi joints."""
        lat = max(6, int(lat_segs))
        lon = max(8, int(lon_segs))
        verts: List[Tuple[float, float, float]] = [(cx, cy, cz - r)]
        for i in range(1, lat):
            phi = -0.5 * math.pi + math.pi * (i / float(lat))
            cp, sp = math.cos(phi), math.sin(phi)
            for j in range(lon):
                th = 2.0 * math.pi * (j / float(lon))
                verts.append((cx + r * cp * math.cos(th), cy + r * cp * math.sin(th), cz + r * sp))
        verts.append((cx, cy, cz + r))
        bot_i = 0
        top_i = len(verts) - 1
        tris: List[Tuple[int, int, int]] = []
        # Bottom cap (outward normal -Z)
        for j in range(lon):
            jn = (j + 1) % lon
            tris.append((bot_i, 1 + jn, 1 + j))
        # Middle rings
        for i in range(lat - 2):
            r0 = 1 + i * lon
            r1 = r0 + lon
            for j in range(lon):
                jn = (j + 1) % lon
                a, b, c, d = r0 + j, r0 + jn, r1 + jn, r1 + j
                tris.append((a, b, c))
                tris.append((a, c, d))
        # Top cap (outward normal +Z)
        last_r = 1 + (lat - 2) * lon
        for j in range(lon):
            jn = (j + 1) % lon
            tris.append((top_i, last_r + j, last_r + jn))
        return MeshData(np.asarray(verts, dtype=np.float64), np.asarray(tris, dtype=np.int32))

    @staticmethod
    def revolved_solid(rz_points: Sequence[Tuple[float, float]], segs: int = 32, cx: float = 0.0, cy: float = 0.0) -> MeshData:
        """Watertight solid of revolution from (r, z) stations (r > 0)."""
        n = max(8, int(segs))
        angs = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
        ca, sa = np.cos(angs), np.sin(angs)
        verts: List[Tuple[float, float, float]] = [
            (cx, cy, float(rz_points[0][1])),
            (cx, cy, float(rz_points[-1][1])),
        ]
        for r, z in rz_points:
            rr = max(0.05, float(r))
            zz = float(z)
            for k in range(n):
                verts.append((cx + rr * float(ca[k]), cy + rr * float(sa[k]), zz))
        tris: List[Tuple[int, int, int]] = []
        ns = len(rz_points)
        # Bottom cap
        for k in range(n):
            kn = (k + 1) % n
            tris.append((0, 2 + kn, 2 + k))
        # Side bands
        for s in range(ns - 1):
            r0 = 2 + s * n
            r1 = 2 + (s + 1) * n
            for k in range(n):
                kn = (k + 1) % n
                tris.append((r0 + k, r0 + kn, r1 + kn))
                tris.append((r0 + k, r1 + kn, r1 + k))
        # Top cap
        rt = 2 + (ns - 1) * n
        for k in range(n):
            kn = (k + 1) % n
            tris.append((1, rt + k, rt + kn))
        return MeshData(verts, tris)

    @staticmethod
    def swept_tube(centers_3d: Sequence[Tuple[float, float, float]], rx: float, rz: float, segs: int = 12) -> MeshData:
        """Watertight swept elliptical tube along a 3D curve (for helical coil springs)."""
        pts = [np.array(p, dtype=np.float64) for p in centers_3d]
        m = len(pts)
        if m < 2:
            return MeshData()
        n = max(6, int(segs))
        angs = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
        verts: List[Tuple[float, float, float]] = []
        rings: List[int] = []
        up_ref = np.array([0.0, 0.0, 1.0])
        for i in range(m):
            if i == 0:
                tang = pts[1] - pts[0]
            elif i == m - 1:
                tang = pts[-1] - pts[-2]
            else:
                tang = pts[i + 1] - pts[i - 1]
            tn = float(np.linalg.norm(tang))
            tang = tang / max(1e-9, tn)
            ref = up_ref if abs(float(np.dot(tang, up_ref))) < 0.92 else np.array([1.0, 0.0, 0.0])
            b1 = np.cross(tang, ref)
            b1 /= max(1e-9, float(np.linalg.norm(b1)))
            b2 = np.cross(tang, b1)
            rings.append(len(verts))
            for a in angs:
                p = pts[i] + b1 * (math.cos(float(a)) * rx) + b2 * (math.sin(float(a)) * rz)
                verts.append((float(p[0]), float(p[1]), float(p[2])))
        c0 = len(verts)
        verts.append((float(pts[0][0]), float(pts[0][1]), float(pts[0][2])))
        c1 = len(verts)
        verts.append((float(pts[-1][0]), float(pts[-1][1]), float(pts[-1][2])))

        tris: List[Tuple[int, int, int]] = []
        for k in range(n):
            kn = (k + 1) % n
            tris.append((c0, rings[0] + kn, rings[0] + k))
            tris.append((c1, rings[-1] + k, rings[-1] + kn))
        for i in range(m - 1):
            r0, r1 = rings[i], rings[i + 1]
            for k in range(n):
                kn = (k + 1) % n
                tris.append((r0 + k, r0 + kn, r1 + kn))
                tris.append((r0 + k, r1 + kn, r1 + k))
        return MeshData(verts, tris)

    @staticmethod
    def build_starter_mesh(preset: str) -> MeshData:
        """Built-in watertight starter models so users can test Flexi & Bobblehead in 1 click."""
        if preset == "flexi_slug":
            # Organic lofted slug/lizard body along X (112 x 28 x 22 mm), flat bottom Z=0
            xs = np.linspace(-56.0, 56.0, 29)
            verts: List[Tuple[float, float, float]] = []
            tris: List[Tuple[int, int, int]] = []
            ns = 18
            angs = np.linspace(0.0, math.pi, ns)  # arch from -Y to +Y over top
            ring_starts: List[int] = []
            for x in xs:
                t = (float(x) + 56.0) / 112.0
                # Tapered head & tail
                env = math.sin(math.pi * max(0.02, min(0.98, t))) ** 0.55
                ry = max(3.2, 14.0 * env * (1.0 + 0.14 * math.sin(t * math.pi * 2.0)))
                rz = max(4.0, 20.0 * env * (1.12 if t < 0.25 else 0.95))
                ring_starts.append(len(verts))
                for a in angs:
                    verts.append((float(x), -ry * math.cos(float(a)), rz * math.sin(float(a))))
            c_left = len(verts)
            verts.append((float(xs[0]), 0.0, 2.0))
            c_right = len(verts)
            verts.append((float(xs[-1]), 0.0, 2.0))
            # Side loft + flat bottom quad strip
            for i in range(len(xs) - 1):
                r0, r1 = ring_starts[i], ring_starts[i + 1]
                for k in range(ns - 1):
                    tris.append((r0 + k, r1 + k, r1 + k + 1))
                    tris.append((r0 + k, r1 + k + 1, r0 + k + 1))
                # Bottom closure connecting first and last arch point
                tris.append((r0 + ns - 1, r1 + ns - 1, r1))
                tris.append((r0 + ns - 1, r1, r0))
            # End caps
            r_first, r_last = ring_starts[0], ring_starts[-1]
            for k in range(ns - 1):
                tris.append((c_left, r_first + k + 1, r_first + k))
                tris.append((c_right, r_last + k, r_last + k + 1))
            tris.append((c_left, r_first, r_first + ns - 1))
            tris.append((c_right, r_last + ns - 1, r_last))
            return MeshData(verts, tris).drop_to_bed(center_xy=True)

        if preset == "flexi_dino":
            # Blocky stylized dino body along X (108 x 24 x 36 mm) with head bump + tail
            xs = np.linspace(-54.0, 54.0, 25)
            verts_d: List[Tuple[float, float, float]] = []
            tris_d: List[Tuple[int, int, int]] = []
            ns = 16
            angs = np.linspace(0.0, math.pi, ns)
            rstarts: List[int] = []
            for x in xs:
                t = (float(x) + 54.0) / 108.0
                if t < 0.22:
                    ry, rz = 12.0 * (0.45 + 2.4 * t), 28.0 + 8.0 * math.sin(t / 0.22 * math.pi)
                elif t < 0.65:
                    ry, rz = 12.5, 22.0 + 4.0 * math.sin((t - 0.22) / 0.43 * math.pi)
                else:
                    u = (1.0 - t) / 0.35
                    ry, rz = max(2.8, 12.0 * u), max(4.5, 20.0 * (u ** 0.75))
                rstarts.append(len(verts_d))
                for a in angs:
                    verts_d.append((float(x), -ry * math.cos(float(a)), rz * math.sin(float(a))))
            cl = len(verts_d)
            verts_d.append((float(xs[0]), 0.0, 3.0))
            cr = len(verts_d)
            verts_d.append((float(xs[-1]), 0.0, 2.0))
            for i in range(len(xs) - 1):
                r0, r1 = rstarts[i], rstarts[i + 1]
                for k in range(ns - 1):
                    tris_d.append((r0 + k, r1 + k, r1 + k + 1))
                    tris_d.append((r0 + k, r1 + k + 1, r0 + k + 1))
                tris_d.append((r0 + ns - 1, r1 + ns - 1, r1))
                tris_d.append((r0 + ns - 1, r1, r0))
            for k in range(ns - 1):
                tris_d.append((cl, rstarts[0] + k + 1, rstarts[0] + k))
                tris_d.append((cr, rstarts[-1] + k, rstarts[-1] + k + 1))
            tris_d.append((cl, rstarts[0], rstarts[0] + ns - 1))
            tris_d.append((cr, rstarts[-1] + ns - 1, rstarts[-1]))
            return MeshData(verts_d, tris_d).drop_to_bed(center_xy=True)

        if preset == "bobble_bust":
            # Classic bust pedestal + shoulders + neck + head (104 mm tall)
            prof = [
                (26.0, 0.0), (26.0, 6.0), (20.0, 12.0), (18.0, 26.0),
                (24.0, 42.0), (21.0, 50.0), (11.5, 56.0), (11.5, 62.0),
                (19.0, 70.0), (22.0, 82.0), (19.5, 94.0), (12.0, 101.0), (4.0, 104.0),
            ]
            return Primitives.revolved_solid(prof, segs=36).drop_to_bed(center_xy=True)

        # Default: "bobble_chibi" — cute stylized chibi character (94 mm tall, neck at ~54% = 51 mm)
        prof = [
            (22.0, 0.0), (22.0, 4.5), (16.5, 8.0), (18.5, 22.0),
            (19.5, 36.0), (16.0, 44.0), (10.5, 49.0), (10.5, 54.0),
            (20.0, 62.0), (24.0, 74.0), (22.0, 85.0), (14.0, 91.5), (4.0, 94.0),
        ]
        return Primitives.revolved_solid(prof, segs=36).drop_to_bed(center_xy=True)


# =============================================================================
# 3. Dual-Engine 3D CSG Core (manifold3d Live + Watertight Pure-NumPy Fallback)
# =============================================================================
class CSGEngine:
    """True 3D CSG booleans using manifold3d, with watertight pure-NumPy slicing fallback."""

    @staticmethod
    def has_manifold() -> bool:
        return m3d is not None

    @staticmethod
    def _to_m3d(mesh: MeshData) -> Any:
        m = mesh.weld(1e-4)
        mm = m3d.Mesh(
            vert_properties=np.ascontiguousarray(m.verts, dtype=np.float32),
            tri_verts=np.ascontiguousarray(m.tris, dtype=np.uint32),
        )
        return m3d.Manifold(mm)

    @staticmethod
    def _from_m3d(mf: Any) -> MeshData:
        mm = mf.to_mesh()
        v = np.asarray(mm.vert_properties, dtype=np.float32)[:, :3]
        t = np.asarray(mm.tri_verts, dtype=np.int32)
        return MeshData(v, t)

    @staticmethod
    def _clip_mesh_axis_fallback(mesh: MeshData, axis: int, val: float, keep_above: bool) -> MeshData:
        """Watertight axis-aligned plane clipper with planar cap closure when manifold3d is absent."""
        if mesh.is_empty():
            return MeshData()
        verts = mesh.verts.tolist()
        out_tris: List[Tuple[int, int, int]] = []
        cap_edges: List[Tuple[int, int]] = []

        def signed(pt: Sequence[float]) -> float:
            d = float(pt[axis]) - float(val)
            return d if keep_above else -d

        def interp(p0: Sequence[float], p1: Sequence[float], d0: float, d1: float) -> int:
            t = d0 / (d0 - d1) if abs(d0 - d1) > 1e-12 else 0.5
            pt = [p0[k] + t * (p1[k] - p0[k]) for k in range(3)]
            pt[axis] = float(val)
            idx = len(verts)
            verts.append(pt)
            return idx

        for a, b, c in mesh.tris.tolist():
            idxs = [a, b, c]
            ds = [signed(verts[i]) for i in idxs]
            inside = [i for i, d in enumerate(ds) if d >= -1e-6]
            if len(inside) == 3:
                out_tris.append((a, b, c))
            elif len(inside) == 0:
                continue
            elif len(inside) == 1:
                i0 = inside[0]
                i1 = (i0 + 1) % 3
                i2 = (i0 + 2) % 3
                p01 = interp(verts[idxs[i0]], verts[idxs[i1]], ds[i0], ds[i1])
                p02 = interp(verts[idxs[i0]], verts[idxs[i2]], ds[i0], ds[i2])
                out_tris.append((idxs[i0], p01, p02))
                cap_edges.append((p01, p02))
            elif len(inside) == 2:
                o0 = [i for i in range(3) if i not in inside][0]
                i1 = (o0 + 1) % 3
                i2 = (o0 + 2) % 3
                p10 = interp(verts[idxs[i1]], verts[idxs[o0]], ds[i1], ds[o0])
                p20 = interp(verts[idxs[i2]], verts[idxs[o0]], ds[i2], ds[o0])
                out_tris.append((idxs[i1], idxs[i2], p20))
                out_tris.append((idxs[i1], p20, p10))
                cap_edges.append((p20, p10))

        # Close cut plane cap via centroid fan over cut boundary segments
        if cap_edges:
            pts_idx = sorted({p for e in cap_edges for p in e})
            c_pt = np.mean(np.asarray([verts[i] for i in pts_idx], dtype=np.float64), axis=0)
            c_pt[axis] = float(val)
            c_idx = len(verts)
            verts.append([float(c_pt[0]), float(c_pt[1]), float(c_pt[2])])
            for p_a, p_b in cap_edges:
                out_tris.append((c_idx, p_b, p_a))

        return MeshData(verts, out_tris).weld(1e-4)

    @staticmethod
    def _make_halfspace_box_m3d(mn: np.ndarray, mx: np.ndarray, axis: int, val: float, keep_above: bool, tilt_deg: float = 0.0) -> Any:
        span = float(np.max(mx - mn)) * 3.0 + 100.0
        cx, cy, cz = 0.5 * float(mn[0] + mx[0]), 0.5 * float(mn[1] + mx[1]), 0.5 * float(mn[2] + mx[2])
        box = m3d.Manifold.cube([span, span, span], center=True)
        if axis == 0:
            off = (val + 0.5 * span) if keep_above else (val - 0.5 * span)
            return box.translate([off, cy, cz])
        if axis == 1:
            off = (val + 0.5 * span) if keep_above else (val - 0.5 * span)
            return box.translate([cx, off, cz])
        # Z cut with optional tilt around X axis
        off_z = 0.5 * span if keep_above else -0.5 * span
        box = box.translate([0.0, 0.0, off_z])
        if abs(tilt_deg) > 0.05:
            box = box.rotate([float(tilt_deg), 0.0, 0.0])
        return box.translate([cx, cy, val])

    @staticmethod
    def split_by_plane(mesh: MeshData, axis: int, val: float, tilt_deg: float = 0.0) -> Tuple[MeshData, MeshData]:
        """Splits a watertight mesh into (lower_part, upper_part) at axis=val."""
        if m3d is not None:
            try:
                mf = CSGEngine._to_m3d(mesh)
                mn, mx = mesh.bounds()
                hb_lo = CSGEngine._make_halfspace_box_m3d(mn, mx, axis, val, False, tilt_deg)
                hb_hi = CSGEngine._make_halfspace_box_m3d(mn, mx, axis, val, True, tilt_deg)
                lo = CSGEngine._from_m3d(mf ^ hb_lo)
                hi = CSGEngine._from_m3d(mf ^ hb_hi)
                if not lo.is_empty() and not hi.is_empty():
                    return lo, hi
            except Exception:
                pass
        lo = CSGEngine._clip_mesh_axis_fallback(mesh, axis, val, False)
        hi = CSGEngine._clip_mesh_axis_fallback(mesh, axis, val, True)
        return lo, hi

    @staticmethod
    def boolean_sub(base: MeshData, cutter: MeshData) -> MeshData:
        if m3d is not None and not base.is_empty() and not cutter.is_empty():
            try:
                res = CSGEngine._from_m3d(CSGEngine._to_m3d(base) - CSGEngine._to_m3d(cutter))
                if not res.is_empty():
                    return res
            except Exception:
                pass
        return base

    @staticmethod
    def boolean_union(a: MeshData, b: MeshData) -> MeshData:
        if a.is_empty():
            return b
        if b.is_empty():
            return a
        if m3d is not None:
            try:
                res = CSGEngine._from_m3d(CSGEngine._to_m3d(a) + CSGEngine._to_m3d(b))
                if not res.is_empty():
                    return res
            except Exception:
                pass
        return MeshData.merge([a, b])


# =============================================================================
# 4. Module 1 (Auto-Flexi Slicer) & Module 2 (STL -> Bobblehead Maker)
# =============================================================================
class FlexiBobbleheadEngine:
    """Unified engine for Print-in-Place Articulated Flexi toys and Bobbleheads."""

    @staticmethod
    def _nest_parts_maxrects(
        items: List[Tuple[str, MeshData]],
        bed_w: float = 250.0,
        bed_h: float = 250.0,
        margin: float = 10.0,
    ) -> List[Tuple[str, MeshData, Tuple[float, float, float]]]:
        """Auto-nest multi-part assemblies on Z=0 with zero XY collisions using built-in MaxRects-BSSF."""
        prepared: List[Tuple[str, MeshData, float, float]] = []
        for name, m in items:
            if m is None or m.is_empty():
                continue
            md = m.drop_to_bed(center_xy=False)
            mn, mx = md.bounds()
            md = md.translate(-float(mn[0]), -float(mn[1]), 0.0)
            sx, sy, _ = md.size()
            prepared.append((name, md, sx, sy))
        if not prepared:
            return []
        if _rp_new_packer is not None:
            try:
                packer = _rp_new_packer(rotation=False)
                for idx, (_, _, sx, sy) in enumerate(prepared):
                    packer.add_rect(max(1, int(math.ceil(sx + margin))), max(1, int(math.ceil(sy + margin))), rid=idx)
                packer.add_bin(int(max(bed_w, sum(p[2] + margin for p in prepared) + 20)), int(max(bed_h, max(p[3] for p in prepared) + 40)))
                packer.pack()
                placed: Dict[int, Tuple[float, float]] = {}
                for _b, x, y, _w, _h, rid in packer.rect_list():
                    placed[int(rid)] = (float(x), float(y))
                if len(placed) == len(prepared):
                    return [(name, md, (placed[idx][0], placed[idx][1], 0.0)) for idx, (name, md, _, _) in enumerate(prepared)]
            except Exception:
                pass
        # Deterministic side-by-side fallback
        out: List[Tuple[str, MeshData, Tuple[float, float, float]]] = []
        cx = 0.0
        for name, md, sx, _ in prepared:
            out.append((name, md, (cx, 0.0, 0.0)))
            cx += sx + margin
        return out

    @staticmethod
    def build_auto_flexi(
        src_mesh: MeshData,
        axis: str = "x",
        segments: int = 6,
        cut_gap_mm: float = 1.2,
        clearance_mm: float = 0.35,
        pin_dia_mm: float = 4.0,
        joint_style: str = "pin_slot",
        flat_bottom_trim_mm: float = 0.4,
        custom_cuts: Optional[List[Dict[str, Any]]] = None,
    ) -> Tuple[List[Tuple[str, MeshData, Tuple[float, float, float]]], Dict[str, Any]]:
        """
        Module 1: Full 3-Axis (X, Y, AND Vertical Z) Articulated Print-in-Place Slicer.
        Supports custom per-cut positions (%) and per-cut Joint Styles:
        pin_slot, chain_link, ball_socket, and split_only — all strictly watertight (0 open edges).
        """
        ax_str = str(axis).lower().strip()
        ax = 0 if ax_str == "x" else (1 if ax_str == "y" else 2)
        gap = max(0.6, min(2.6, float(cut_gap_mm)))
        clr = max(0.20, min(0.60, float(clearance_mm)))
        pin_r = max(1.1, min(3.5, float(pin_dia_mm) * 0.5))
        trim_z = max(0.0, min(3.0, float(flat_bottom_trim_mm)))

        mesh = src_mesh.drop_to_bed(center_xy=True)
        if trim_z > 0.05:
            _, trimmed = CSGEngine.split_by_plane(mesh, 2, trim_z)
            if not trimmed.is_empty():
                mesh = trimmed.drop_to_bed(center_xy=True)

        mn, mx = mesh.bounds()
        u_min, u_max = float(mn[ax]), float(mx[ax])
        span = u_max - u_min
        if span < 14.0:
            raise ValueError(f"Model is too short along axis {ax_str.upper()} ({span:.1f} mm < 14 mm).")

        # Build sorted list of (cut_pos_mm, joint_style) from custom_cuts or uniform segments
        cut_defs: List[Tuple[float, str]] = []
        if custom_cuts and len(custom_cuts) >= 1:
            cleaned = []
            for c in custom_cuts[:11]:
                pct = max(6.0, min(94.0, float(c.get("pct", 50.0))))
                st = str(c.get("style", joint_style or "pin_slot")).lower()
                if st not in ("pin_slot", "chain_link", "ball_socket", "split_only"):
                    st = "pin_slot"
                cleaned.append((u_min + span * (pct / 100.0), st))
            cleaned.sort(key=lambda item: item[0])
            # Filter out cuts closer than gap + 2.2 mm so segments never vanish
            for pos, st in cleaned:
                if not cut_defs or (pos - cut_defs[-1][0]) >= (gap + 2.2):
                    cut_defs.append((pos, st))
        if not cut_defs:
            n_seg = max(2, min(12, int(segments)))
            default_st = str(joint_style or "pin_slot").lower()
            for pos in np.linspace(u_min + span * 0.14, u_max - span * 0.14, n_seg - 1).tolist():
                cut_defs.append((float(pos), default_st))

        cut_positions = [c[0] for c in cut_defs]
        cut_styles = [c[1] for c in cut_defs]

        # Slice body into segments with safe print gap between adjacent segments
        seg_meshes: List[MeshData] = []
        rem = mesh
        for c_pos in cut_positions:
            seg_lo, _ = CSGEngine.split_by_plane(rem, ax, c_pos - 0.5 * gap)
            _, rem = CSGEngine.split_by_plane(rem, ax, c_pos + 0.5 * gap)
            if not seg_lo.is_empty():
                seg_meshes.append(seg_lo)
        if not rem.is_empty():
            seg_meshes.append(rem)

        # Measure narrower local orthogonal cross-section at every cut plane
        o1_col, o2_col = (1, 2) if ax == 0 else ((0, 2) if ax == 1 else (0, 1))
        verts_all = mesh.verts
        u_all = verts_all[:, ax]
        o1_all = verts_all[:, o1_col]
        o2_all = verts_all[:, o2_col]

        def _local_hinge_spec(c_pos: float, st: str) -> Dict[str, Any]:
            def _extents(u_a: float, u_b: float) -> Tuple[float, float, float, float]:
                m = (u_all >= u_a) & (u_all <= u_b)
                if int(np.count_nonzero(m)) < 6:
                    mid = 0.5 * (u_a + u_b)
                    order = np.argsort(np.abs(u_all - mid))[:12]
                    lo1, lo2 = o1_all[order], o2_all[order]
                else:
                    lo1, lo2 = o1_all[m], o2_all[m]
                return float(lo1.min()), float(lo1.max()), float(lo2.min()), float(lo2.max())

            half_win = max(2.2, min(5.0, span / float(max(3, len(cut_positions) + 1) * 2.8)))
            a1, b1, c1, d1 = _extents(c_pos - half_win, c_pos)
            a2, b2, c2, d2 = _extents(c_pos, c_pos + half_win + 2.8)
            o1_lo, o1_hi = max(a1, a2), min(b1, b2)
            if o1_hi <= o1_lo + 1.8:
                o1_lo, o1_hi = min(a1, a2), max(b1, b2)
            o2_lo, o2_hi = max(c1, c2), min(d1, d2)
            if o2_hi <= o2_lo + 1.8:
                o2_lo, o2_hi = min(c1, c2), max(d1, d2)

            loc_w = max(2.5, o1_hi - o1_lo)
            loc_h = max(2.5, o2_hi - o2_lo)
            o1_mid = 0.5 * (o1_lo + o1_hi)
            o2_mid = 0.5 * (o2_lo + o2_hi)
            min_dim = min(loc_w, loc_h)

            # Guaranteed unbroken solid eyelet/loop around (pin_r + clr) with >= 0.95 mm wall on all sides
            outer_wall = 0.75 if loc_h >= 8.0 else 0.45
            avail_h = max(3.2, loc_h - 2.0 * outer_wall - 4.0 * clr)
            loc_pin_r = max(0.80, min(pin_r, avail_h / 3.3, loc_w * 0.14))
            loc_ring_wall = max(0.95, min(max(1.25, loc_pin_r * 0.68), max(0.95, (avail_h - 2.0 * loc_pin_r) * 0.5)))
            loc_hook_thick = 2.0 * (loc_pin_r + clr + loc_ring_wall)
            loc_pin_span = max(2.2, min(6.5 + clr + 1.2, loc_w * 0.40))
            loc_slot_half = max(1.05, min(loc_pin_span - 1.1, loc_w * 0.25))
            loc_arm_half = max(0.70, min(loc_slot_half - clr, loc_slot_half * 0.76))

            slot_w_half = loc_hook_thick * 0.5 + clr
            if ax in (0, 1):
                z_min_s = o2_lo + slot_w_half + outer_wall
                z_max_s = max(z_min_s, o2_hi - slot_w_half - outer_wall)
                o2_target = max(z_min_s, min(z_max_s, o2_lo + min(loc_h * 0.48, 9.0)))
            else:
                o2_target = o2_mid

            warn = ""
            if st != "split_only" and min_dim < 5.0:
                warn = f"Narrow cross-section ({loc_w:.1f}x{loc_h:.1f} mm) — micro-hinge applied"
            return {
                "style": st, "o1_mid": o1_mid, "o2_mid": o2_target,
                "o1_lo": o1_lo, "o1_hi": o1_hi, "o2_lo": o2_lo, "o2_hi": o2_hi,
                "loc_w": loc_w, "loc_h": loc_h, "pin_r": loc_pin_r,
                "ring_wall": loc_ring_wall,
                "pin_span": loc_pin_span, "slot_half": loc_slot_half,
                "arm_half": loc_arm_half, "hook_thick": loc_hook_thick, "warn": warn,
            }

        cut_specs = [_local_hinge_spec(cp, st) for cp, st in cut_defs]
        cut_warnings = [f"Cut #{i+1}: {sp['warn']}" for i, sp in enumerate(cut_specs) if sp["warn"]]

        def _axis_box(u0: float, u1: float, v0: float, v1: float, w0: float, w1: float) -> MeshData:
            if ax == 0:
                return Primitives.box(u0, v0, w0, u1, v1, w1)
            if ax == 1:
                return Primitives.box(v0, u0, w0, v1, u1, w1)
            return Primitives.box(v0, w0, u0, v1, w1, u1)

        def _axis_pin(u_c: float, v0: float, v1: float, w_c: float, r: float) -> MeshData:
            if ax == 0:
                return Primitives.cylinder_y(u_c, w_c, v0, v1, r, segs=20)
            if ax == 1:
                return Primitives.cylinder_x(u_c, w_c, v0, v1, r, segs=20)
            # Vertical Z-axis cut: pin runs horizontally along X (o1 = X, o2 = Y, u = Z)
            return Primitives.cylinder_x(w_c, u_c, v0, v1, r, segs=20)

        def _axis_sphere(u_c: float, v_c: float, w_c: float, r: float) -> MeshData:
            if ax == 0:
                return Primitives.sphere(u_c, v_c, w_c, r)
            if ax == 1:
                return Primitives.sphere(v_c, u_c, w_c, r)
            return Primitives.sphere(v_c, w_c, u_c, r)

        final_parts: List[Tuple[str, MeshData, Tuple[float, float, float]]] = []
        for idx, sm in enumerate(seg_meshes):
            cur = sm
            # Female side on lower-u face of segment (idx > 0)
            if idx > 0 and (idx - 1) < len(cut_specs):
                c_prev = cut_positions[idx - 1]
                sp = cut_specs[idx - 1]
                st = sp["style"]
                pr = sp["pin_r"]
                vm, wm = sp["o1_mid"], sp["o2_mid"]
                if st in ("pin_slot", "chain_link"):
                    sh, ps = sp["slot_half"], sp["pin_span"]
                    ht, rw = sp["hook_thick"], sp["ring_wall"]
                    slot_w_half = ht * 0.5 + clr
                    w_lo = wm - slot_w_half
                    w_hi = wm + slot_w_half
                    pin_u = c_prev + 0.5 * gap + pr + clr + 0.5
                    arm_u_max = pin_u + pr + clr + rw + (0.45 if st == "chain_link" else 0.0)
                    slot_u_max = arm_u_max + clr + 0.55
                    slot_cut = _axis_box(
                        c_prev + 0.5 * gap - 0.5, slot_u_max,
                        vm - sh, vm + sh, w_lo, w_hi,
                    )
                    cur = CSGEngine.boolean_sub(cur, slot_cut)
                    pin = _axis_pin(pin_u, vm - ps, vm + ps, wm, pr)
                    cur = CSGEngine.boolean_union(cur, pin)
                elif st == "ball_socket":
                    ball_r = max(1.1, min(pr * 1.18, min(sp["loc_w"], sp["loc_h"]) * 0.28))
                    ball_u = c_prev + 0.5 * gap + ball_r + clr + 0.5
                    cav = _axis_sphere(ball_u, vm, wm, ball_r + clr)
                    entry = _axis_box(
                        c_prev + 0.5 * gap - 0.5, ball_u,
                        vm - ball_r * 0.72 - clr, vm + ball_r * 0.72 + clr,
                        wm - ball_r * 0.72 - clr, wm + ball_r * 0.72 + clr,
                    )
                    cur = CSGEngine.boolean_sub(cur, CSGEngine.boolean_union(cav, entry))

            # Male side on upper-u face of segment (idx < len - 1)
            if idx < len(seg_meshes) - 1 and idx < len(cut_specs):
                c_next = cut_positions[idx]
                sp = cut_specs[idx]
                st = sp["style"]
                pr = sp["pin_r"]
                vm, wm = sp["o1_mid"], sp["o2_mid"]
                if st in ("pin_slot", "chain_link"):
                    ah, ht, rw = sp["arm_half"], sp["hook_thick"], sp["ring_wall"]
                    pin_u = c_next + 0.5 * gap + pr + clr + 0.5
                    arm_u_max = pin_u + pr + clr + rw + (0.45 if st == "chain_link" else 0.0)
                    arm = _axis_box(
                        c_next - 0.5 * gap - 1.6, arm_u_max,
                        vm - ah, vm + ah, wm - ht * 0.5, wm + ht * 0.5,
                    )
                    hole = _axis_pin(pin_u, vm - ah - 0.8, vm + ah + 0.8, wm, pr + clr)
                    arm = CSGEngine.boolean_sub(arm, hole)
                    cur = CSGEngine.boolean_union(cur, arm)
                elif st == "ball_socket":
                    ball_r = max(1.1, min(pr * 1.18, min(sp["loc_w"], sp["loc_h"]) * 0.28))
                    ball_u = c_next + 0.5 * gap + ball_r + clr + 0.5
                    stem_r = max(0.75, ball_r * 0.52)
                    stem = _axis_box(
                        c_next - 0.5 * gap - 1.4, ball_u,
                        vm - stem_r, vm + stem_r, wm - stem_r, wm + stem_r,
                    )
                    ball = _axis_sphere(ball_u, vm, wm, ball_r)
                    cur = CSGEngine.boolean_union(cur, CSGEngine.boolean_union(stem, ball))

            final_parts.append((f"Flexi_Seg_{idx + 1}", cur, (0.0, 0.0, 0.0)))

        tot_tris = sum(len(m.tris) for _, m, _ in final_parts)
        tot_vol = round(sum(m.volume_cm3() for _, m, _ in final_parts), 2)
        tot_oe = sum(m.count_open_edges() for _, m, _ in final_parts)
        floating_segs: List[str] = []
        if tot_tris <= 150000:
            for pname, m, _ in final_parts:
                n_sh = m.count_shells()
                if n_sh > 1:
                    floating_segs.append(f"{pname} ({n_sh} disconnected shells)")
        if floating_segs:
            cut_warnings.append("Floating/disconnected fragments detected in: " + ", ".join(floating_segs))
        return final_parts, {
            "mode": "flexi",
            "axis": ax_str,
            "segments": len(final_parts),
            "cuts": len(cut_defs),
            "triangles": tot_tris,
            "volume_cm3": tot_vol,
            "open_edges": tot_oe,
            "cut_warnings": cut_warnings,
            "floating_parts": floating_segs,
            "engine": "manifold3d" if CSGEngine.has_manifold() else "numpy_fallback",
        }

    @staticmethod
    def build_compliant_s_spring(
        plug_dia_mm: float = 11.4,
        plug_len_mm: float = 10.0,
        spring_len_mm: float = 28.0,
        width_mm: float = 10.0,
        blade_mm: float = 1.4,
        waves: int = 4,
    ) -> MeshData:
        """
        Flat-printed compliant S/Z bobblehead spring (prints flat on Z=0 so layer lines
        run continuously along the flex path — max durability in PLA/PETG, 0 open edges!).
        """
        pd = max(5.0, min(20.0, float(plug_dia_mm)))
        pl = max(6.0, min(18.0, float(plug_len_mm)))
        sl = max(14.0, min(50.0, float(spring_len_mm)))
        w = max(5.0, min(16.0, float(width_mm)))
        bt = max(0.9, min(2.6, float(blade_mm)))
        nw = max(2, min(7, int(waves)))
        amp = max(6.0, pd * 0.65)

        # Clean flat-printed serpentine compliant flexure (crisp open air gaps, zero self-overlap)
        nw = max(2, min(4, int(waves)))
        bt = max(1.3, min(2.2, float(blade_mm)))
        sl = max(sl, float(nw * 2) * (bt + 2.6))
        amp = max(6.5, pd * 0.72)
        half_bt = bt * 0.5
        parts_s: List[MeshData] = [
            Primitives.box(0.0, -pd * 0.5, 0.0, pl, pd * 0.5, w),
            Primitives.box(pl + sl, -pd * 0.5, 0.0, pl + sl + pl, pd * 0.5, w),
        ]
        n_segs = nw * 2
        pitch = sl / float(n_segs)
        # Entry stem from plug_a to first wave x
        x_prev = pl
        y_prev = 0.0
        for i in range(n_segs):
            x_bar = pl + (i + 0.5) * pitch
            y_next = amp if (i % 2 == 0) else -amp
            # Horizontal connector at y_prev from x_prev to x_bar
            x0_h, x1_h = min(x_prev, x_bar) - half_bt, max(x_prev, x_bar) + half_bt
            parts_s.append(Primitives.box(x0_h, y_prev - half_bt, 0.0, x1_h, y_prev + half_bt, w))
            # Vertical flexure leaf at x_bar from y_prev to y_next
            y0_v, y1_v = min(y_prev, y_next) - half_bt, max(y_prev, y_next) + half_bt
            parts_s.append(Primitives.box(x_bar - half_bt, y0_v, 0.0, x_bar + half_bt, y1_v, w))
            x_prev = x_bar
            y_prev = y_next
        # Final return to y=0 and into plug_b
        x_end = pl + sl
        parts_s.append(Primitives.box(x_prev - half_bt, y_prev - half_bt, 0.0, x_end + 0.6, y_prev + half_bt, w))
        y0_f, y1_f = min(0.0, y_prev) - half_bt, max(0.0, y_prev) + half_bt
        parts_s.append(Primitives.box(x_end - bt, y0_f, 0.0, x_end + 0.6, y1_f, w))
        parts_s.append(Primitives.box(pl - 0.6, -half_bt, 0.0, pl + half_bt, half_bt, w))

        res = parts_s[0]
        for pm in parts_s[1:]:
            res = CSGEngine.boolean_union(res, pm)
        return res.drop_to_bed(center_xy=True)

    @staticmethod
    def build_helical_bobble_spring(
        outer_dia_mm: float = 12.0,
        height_mm: float = 26.0,
        wire_dia_mm: float = 2.0,
        turns: int = 5,
    ) -> MeshData:
        """3D-printable cylindrical helical bobblehead coil spring with end seating plugs (0 open edges)."""
        r_coil = max(3.5, min(14.0, float(outer_dia_mm) * 0.5 - float(wire_dia_mm) * 0.5))
        h = max(14.0, min(55.0, float(height_mm)))
        wr = max(0.75, min(2.0, float(wire_dia_mm) * 0.5))
        nt = max(3, min(10, int(turns)))
        plug_h = 4.0
        coil_h = max(8.0, h - 2.0 * plug_h)

        n_pts = nt * 24 + 1
        pts: List[Tuple[float, float, float]] = []
        for i in range(n_pts):
            t = i / float(n_pts - 1)
            ang = t * nt * 2.0 * math.pi
            pts.append((r_coil * math.cos(ang), r_coil * math.sin(ang), plug_h + t * coil_h))
        helix = Primitives.swept_tube(pts, rx=wr, rz=wr, segs=10)
        bot_plug = Primitives.cylinder_z(0.0, 0.0, 0.0, plug_h + wr * 0.6, r_coil + wr, r_coil + wr, segs=28)
        top_plug = Primitives.cylinder_z(0.0, 0.0, h - plug_h - wr * 0.6, h, r_coil + wr, r_coil + wr, segs=28)
        return CSGEngine.boolean_union(CSGEngine.boolean_union(helix, bot_plug), top_plug).drop_to_bed(center_xy=True)

    @staticmethod
    def build_bobblehead(
        src_mesh: MeshData,
        neck_cut_pct: float = 54.0,
        tilt_deg: float = 0.0,
        head_scale: float = 1.20,
        spring_type: str = "compliant_s",
        socket_dia_mm: float = 12.0,
        socket_depth_mm: float = 12.0,
        clearance_mm: float = 0.28,
    ) -> Tuple[List[Tuple[str, MeshData, Tuple[float, float, float]]], Dict[str, Any]]:
        """
        Module 2: Split any figure into Body + Scaled Head with spring cavities +
        optional printable spring (Compliant S-Spring, Helical Coil, or Metal Spring Sockets).
        """
        mesh = src_mesh.drop_to_bed(center_xy=True)
        mn, mx = mesh.bounds()
        total_h = float(mx[2] - mn[2])
        if total_h < 25.0:
            raise ValueError("Figure height is too small (< 25 mm) for a bobblehead.")

        pct = max(25.0, min(80.0, float(neck_cut_pct)))
        cut_z = float(mn[2]) + total_h * (pct / 100.0)
        h_scale = max(1.0, min(1.5, float(head_scale)))
        sock_d = max(5.0, min(22.0, float(socket_dia_mm)))
        sock_depth = max(5.0, min(24.0, float(socket_depth_mm)))
        clr = max(0.15, min(0.50, float(clearance_mm)))

        # Auto-clamp cavity diameter to 72% of local neck cross-section width so narrow necks never blow out
        neck_mask = np.abs(mesh.verts[:, 2] - cut_z) <= max(2.5, total_h * 0.06)
        socket_clamped = False
        if int(np.count_nonzero(neck_mask)) >= 6:
            nv = mesh.verts[neck_mask]
            neck_min_w = min(float(nv[:, 0].max() - nv[:, 0].min()), float(nv[:, 1].max() - nv[:, 1].min()))
            max_safe_d = max(4.2, neck_min_w * 0.72 - 2.0 * clr)
            if sock_d > max_safe_d:
                sock_d = round(max_safe_d, 2)
                socket_clamped = True
        r_sock = 0.5 * sock_d + clr

        body_raw, head_raw = CSGEngine.split_by_plane(mesh, 2, cut_z, tilt_deg=float(tilt_deg))
        if body_raw.is_empty() or head_raw.is_empty():
            raise ValueError("Neck cut plane missed the model. Adjust Neck Cut Height (%).")

        # Scale head while keeping cut face grounded cleanly
        head_scaled = head_raw.scale_about_center(h_scale, h_scale, h_scale).drop_to_bed(center_xy=True)
        body_clean = body_raw.drop_to_bed(center_xy=True)

        st = str(spring_type or "compliant_s").lower()

        # Cut matching spring cavity into top of Body and bottom of Head:
        # - compliant_s: anti-rotation SQUARE sockets matching the flat-printed square S-spring plugs
        # - helical_coil / metal_socket: ROUND cylindrical sockets matching cylindrical springs
        b_mn, b_mx = body_clean.bounds()
        b_top_mask = body_clean.verts[:, 2] >= float(b_mx[2]) - 1.2
        if int(np.count_nonzero(b_top_mask)) >= 6:
            bt_v = body_clean.verts[b_top_mask]
            b_cx = 0.5 * float(bt_v[:, 0].min() + bt_v[:, 0].max())
            b_cy = 0.5 * float(bt_v[:, 1].min() + bt_v[:, 1].max())
        else:
            b_cx = 0.5 * float(b_mn[0] + b_mx[0])
            b_cy = 0.5 * float(b_mn[1] + b_mx[1])
        b_z0 = max(2.0, float(b_mx[2]) - sock_depth)
        b_z1 = float(b_mx[2]) + 2.0

        h_mn, h_mx = head_scaled.bounds()
        h_bot_mask = head_scaled.verts[:, 2] <= float(h_mn[2]) + 1.2
        if int(np.count_nonzero(h_bot_mask)) >= 6:
            hb_v = head_scaled.verts[h_bot_mask]
            h_cx = 0.5 * float(hb_v[:, 0].min() + hb_v[:, 0].max())
            h_cy = 0.5 * float(hb_v[:, 1].min() + hb_v[:, 1].max())
        else:
            h_cx = 0.5 * float(h_mn[0] + h_mx[0])
            h_cy = 0.5 * float(h_mn[1] + h_mx[1])
        h_z0 = -1.0
        h_z1 = min(float(h_mx[2]) - 3.0, sock_depth)

        sq_side = max(5.0, min(16.0, sock_d))
        if st == "compliant_s":
            sq_half = 0.5 * sq_side + clr
            body_cutter = Primitives.box(b_cx - sq_half, b_cy - sq_half, b_z0, b_cx + sq_half, b_cy + sq_half, b_z1)
            head_cutter = Primitives.box(h_cx - sq_half, h_cy - sq_half, h_z0, h_cx + sq_half, h_cy + sq_half, h_z1)
        else:
            body_cutter = Primitives.cylinder_z(b_cx, b_cy, b_z0, b_z1, r_sock, r_sock, segs=32)
            head_cutter = Primitives.cylinder_z(h_cx, h_cy, h_z0, h_z1, r_sock, r_sock, segs=32)

        body_final = CSGEngine.boolean_sub(body_clean, body_cutter).drop_to_bed(center_xy=True)
        head_final = CSGEngine.boolean_sub(head_scaled, head_cutter).drop_to_bed(center_xy=True)

        raw_parts: List[Tuple[str, MeshData]] = [
            ("Bobblehead_Body", body_final),
            (f"Bobblehead_Head_{h_scale:.2f}x", head_final),
        ]

        if st == "compliant_s":
            # Exact square plug (sock_d x sock_d) fits inside (sock_d + 2*clr) square socket with exact `clr` per side
            plug_side = sq_side
            spr = FlexiBobbleheadEngine.build_compliant_s_spring(
                plug_dia_mm=plug_side,
                plug_len_mm=max(6.0, sock_depth - 1.0),
                spring_len_mm=max(24.0, plug_side * 2.2),
                width_mm=plug_side,
                blade_mm=1.6,
                waves=3,
            )
            raw_parts.append(("Bobblehead_Compliant_S_Spring", spr))
        elif st == "helical_coil":
            spr = FlexiBobbleheadEngine.build_helical_bobble_spring(
                outer_dia_mm=max(7.0, sock_d - 0.3),
                height_mm=max(22.0, sock_depth * 2.0 + 10.0),
                wire_dia_mm=2.0,
                turns=5,
            )
            raw_parts.append(("Bobblehead_Helical_Spring", spr))

        nested = FlexiBobbleheadEngine._nest_parts_maxrects(raw_parts)
        tot_tris = sum(len(m.tris) for _, m, _ in nested)
        tot_vol = round(sum(m.volume_cm3() for _, m, _ in nested), 2)
        tot_oe = sum(m.count_open_edges() for _, m, _ in nested)
        return nested, {
            "mode": "bobblehead",
            "parts": len(nested),
            "spring_type": st,
            "cut_z_mm": round(cut_z, 1),
            "effective_socket_mm": round(sock_d, 1),
            "socket_clamped": socket_clamped,
            "triangles": tot_tris,
            "volume_cm3": tot_vol,
            "open_edges": tot_oe,
            "engine": "manifold3d" if CSGEngine.has_manifold() else "numpy_fallback",
        }


# =============================================================================
# 5. Native Dark-Mode Ultrawide/HiDPI UI & Settings Panel
# =============================================================================
MAIN_UI_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Orca Flexi &amp; Bobblehead Studio</title>
<style>
:root{--bg:#0b1120;--card:#111827;--card2:#162033;--border:#1f2937;--fg:#f1f5f9;--muted:#94a3b8;--pri:#0ea5e9;--pri2:#38bdf8;--ok:#10b981;--warn:#f59e0b;--err:#ef4444}
*{box-sizing:border-box}
html,body{margin:0;padding:10px;background:var(--bg) !important;color:var(--fg) !important;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;font-size:12.5px;color-scheme:dark}
.app-shell{width:100%;max-width:1180px;margin:0 auto}
.topbar{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:8px}
.brand h1{margin:0;font-size:15px;font-weight:700;letter-spacing:-0.01em;color:var(--pri2)}
.badge{font-size:10.5px;padding:2px 7px;border-radius:99px;background:rgba(14,165,233,.16);color:var(--pri2);border:1px solid rgba(56,189,248,.3)}
.top-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.btn-xs{background:var(--card2);color:var(--fg);border:1px solid var(--border);border-radius:6px;padding:4px 8px;font-size:11px;cursor:pointer;font-weight:600}
.btn-xs:hover{border-color:var(--pri2);color:var(--pri2)}
.btn-xs.active{background:rgba(14,165,233,.22);border-color:var(--pri2);color:#fff}
.recipes{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:9px;align-items:center}
.recipes .rlbl{font-size:10.5px;color:var(--muted);font-weight:600;text-transform:uppercase;letter-spacing:.04em}
.pill{background:var(--card2);border:1px solid var(--border);color:var(--fg);border-radius:99px;padding:4px 10px;font-size:11px;cursor:pointer;font-weight:600;transition:.15s}
.pill:hover{border-color:var(--pri);color:var(--pri2);background:rgba(14,165,233,.12)}
.tabs{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-bottom:10px}
.tab-btn{padding:8px 10px;border-radius:8px;border:1px solid var(--border);background:var(--card);color:var(--muted);font-weight:700;font-size:12px;cursor:pointer;transition:.15s}
.tab-btn.active{background:linear-gradient(135deg,#0284c7,#0ea5e9);color:#fff;border-color:transparent;box-shadow:0 2px 10px rgba(14,165,233,.28)}
.grid-main{display:grid;grid-template-columns:1.15fr 1fr;gap:10px;align-items:start}
@media(max-width:780px){.grid-main{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:11px}
.card-title{font-size:11.5px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;color:var(--pri2);margin:0 0 8px 0;display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap}
.dropzone{border:1.5px dashed #334155;border-radius:8px;padding:9px 10px;text-align:center;background:rgba(15,23,42,.55);cursor:pointer;transition:.15s;margin-bottom:8px}
.dropzone:hover,.dropzone.drag{border-color:var(--pri2);background:rgba(14,165,233,.10)}
.dropzone strong{display:block;font-size:12px;color:var(--fg);margin-bottom:2px}
.dropzone span{font-size:11px;color:var(--muted)}
.cam-bar{display:flex;align-items:center;justify-content:space-between;gap:5px;flex-wrap:wrap;margin-bottom:6px}
.cam-group{display:flex;gap:4px;flex-wrap:wrap}
.prev-wrap{position:relative;width:100%;height:300px;background:#070d19;border:1px solid #1e293b;border-radius:8px;overflow:hidden;margin-bottom:6px;user-select:none}
#prevCanvas{width:100%;height:100%;display:block;cursor:grab}
#prevCanvas:active{cursor:grabbing}
.prev-legend{display:flex;justify-content:space-between;align-items:center;font-size:10.5px;color:var(--muted);gap:6px;flex-wrap:wrap}
.dot{display:inline-block;width:7px;height:7px;border-radius:99px;margin-right:3px;vertical-align:middle}
.field-grid{display:grid;grid-template-columns:1fr 1fr;gap:7px;margin-bottom:7px}
.field-grid.cols3{grid-template-columns:1fr 1fr 1fr}
.field{display:flex;flex-direction:column;gap:3px}
.field label{font-size:11px;color:var(--muted);font-weight:600}
input[type=number],input[type=text],select{width:100%;background:#0f172a;color:var(--fg);border:1px solid #334155;border-radius:6px;padding:6px 8px;font-size:12px;color-scheme:dark}
input[type=range]{width:100%;accent-color:var(--pri)}
.cut-toolbar{display:flex;align-items:center;justify-content:space-between;gap:6px;margin:8px 0 6px 0;flex-wrap:wrap}
.cut-list{display:flex;flex-direction:column;gap:5px;max-height:195px;overflow-y:auto;padding-right:2px;margin-bottom:8px}
.cut-row{display:grid;grid-template-columns:auto 1fr auto auto auto;align-items:center;gap:5px;padding:5px 7px;border-radius:7px;background:#0f172a;border:1px solid #1e293b;font-size:11px;cursor:pointer;transition:.12s}
.cut-row.sel{border-color:var(--pri2);background:rgba(14,165,233,.12)}
.cut-row.bad{border-color:rgba(239,68,68,.55)}
.cut-row.thin{border-color:rgba(245,158,11,.50)}
.cut-idx{font-weight:700;color:var(--pri2);min-width:22px}
.cut-row select{padding:3px 5px;font-size:11px}
.cut-row input[type=number]{width:56px;padding:3px 5px;font-size:11px;text-align:right}
.q-pill{font-size:10px;font-weight:700;padding:2px 6px;border-radius:99px;white-space:nowrap}
.q-ok{background:rgba(16,185,129,.16);color:#6ee7b7;border:1px solid rgba(16,185,129,.35)}
.q-thin{background:rgba(245,158,11,.16);color:#fde68a;border:1px solid rgba(245,158,11,.4)}
.q-bad{background:rgba(239,68,68,.18);color:#fca5a5;border:1px solid rgba(239,68,68,.45)}
.cut-del{background:transparent;border:none;color:var(--muted);font-weight:700;font-size:13px;cursor:pointer;padding:0 4px}
.cut-del:hover{color:#f87171}
.advisor{border-radius:7px;padding:7px 9px;font-size:11.2px;margin-bottom:8px;display:none;line-height:1.4}
.advisor.show{display:block}
.advisor.warn{background:rgba(245,158,11,.13);border:1px solid rgba(245,158,11,.45);color:#fde68a}
.advisor.err{background:rgba(239,68,68,.14);border:1px solid rgba(239,68,68,.48);color:#fca5a5}
.advisor.ok{background:rgba(16,185,129,.12);border:1px solid rgba(16,185,129,.35);color:#6ee7b7}
.action-bar{display:grid;grid-template-columns:1fr auto;gap:7px;margin-top:8px}
.btn-pri{background:linear-gradient(135deg,#0284c7,#0ea5e9);color:#fff;border:none;border-radius:8px;padding:9px 14px;font-weight:700;font-size:12.5px;cursor:pointer}
.btn-pri:hover{filter:brightness(1.08)}
.btn-pri:disabled{opacity:.5;cursor:wait}
.btn-sec{background:var(--card2);color:var(--fg);border:1px solid #334155;border-radius:8px;padding:9px 12px;font-weight:600;font-size:12px;cursor:pointer}
.btn-sec:hover{border-color:var(--pri2);color:var(--pri2)}
.status{margin-top:8px;padding:8px 10px;border-radius:8px;font-size:11.5px;background:rgba(15,23,42,.7);border:1px solid var(--border);color:var(--muted);min-height:34px;display:flex;align-items:center}
.status.ok{border-color:rgba(16,185,129,.45);color:#6ee7b7;background:rgba(16,185,129,.09)}
.status.warn{border-color:rgba(245,158,11,.5);color:#fde68a;background:rgba(245,158,11,.10)}
.status.err{border-color:rgba(239,68,68,.5);color:#fca5a5;background:rgba(239,68,68,.10)}
.sec{display:none}.sec.active{display:block}
.est-bar{display:flex;justify-content:space-between;align-items:center;padding:6px 9px;border-radius:7px;background:rgba(15,23,42,.75);border:1px solid var(--border);font-size:11px;margin-top:6px}
html[data-theme="light"]{--bg:#f1f5f9;--card:#ffffff;--card2:#f8fafc;--border:#cbd5e1;--fg:#0f172a;--muted:#475569;--pri:#0284c7;--pri2:#0369a1;color-scheme:light}
html[data-theme="light"],html[data-theme="light"] body{background:var(--bg) !important;color:var(--fg) !important;color-scheme:light}
html[data-theme="light"] .card{box-shadow:0 1px 3px rgba(15,23,42,.06)}
html[data-theme="light"] .badge{background:rgba(2,132,199,.10);color:#0369a1;border-color:rgba(2,132,199,.28)}
html[data-theme="light"] .btn-xs.active{background:#0284c7;border-color:#0284c7;color:#fff}
html[data-theme="light"] .dropzone{background:#f8fafc;border-color:#94a3b8}
html[data-theme="light"] .dropzone:hover,html[data-theme="light"] .dropzone.drag{background:rgba(2,132,199,.07);border-color:#0284c7}
html[data-theme="light"] input[type=number],html[data-theme="light"] input[type=text],html[data-theme="light"] select{background:#ffffff;color:#0f172a;border-color:#cbd5e1;color-scheme:light}
html[data-theme="light"] .cut-row{background:#f8fafc;border-color:#cbd5e1}
html[data-theme="light"] .cut-row.sel{background:rgba(2,132,199,.09);border-color:#0284c7}
html[data-theme="light"] .q-ok{background:rgba(16,185,129,.12);color:#047857;border-color:rgba(16,185,129,.35)}
html[data-theme="light"] .q-thin{background:rgba(245,158,11,.14);color:#b45309;border-color:rgba(245,158,11,.40)}
html[data-theme="light"] .q-bad{background:rgba(239,68,68,.12);color:#b91c1c;border-color:rgba(239,68,68,.40)}
html[data-theme="light"] .advisor.ok{background:rgba(16,185,129,.10);color:#047857;border-color:rgba(16,185,129,.35)}
html[data-theme="light"] .advisor.warn{background:rgba(245,158,11,.12);color:#b45309;border-color:rgba(245,158,11,.42)}
html[data-theme="light"] .advisor.err{background:rgba(239,68,68,.10);color:#b91c1c;border-color:rgba(239,68,68,.40)}
html[data-theme="light"] .btn-sec{background:#f8fafc;color:#0f172a;border-color:#cbd5e1}
html[data-theme="light"] .status{background:#f8fafc;border-color:#cbd5e1;color:#475569}
html[data-theme="light"] .status.ok{background:rgba(16,185,129,.10);color:#047857;border-color:rgba(16,185,129,.40)}
html[data-theme="light"] .status.warn{background:rgba(245,158,11,.12);color:#b45309;border-color:rgba(245,158,11,.45)}
html[data-theme="light"] .status.err{background:rgba(239,68,68,.10);color:#b91c1c;border-color:rgba(239,68,68,.45)}
html[data-theme="light"] .est-bar{background:#f8fafc;border-color:#cbd5e1;color:#0f172a}
</style>
</head>
<body>
<div class="app-shell">
  <div class="topbar">
    <div class="brand">
      <h1>Orca Flexi &amp; Bobblehead Studio</h1>
      <span class="badge">v__PLUGIN_VERSION__ · 3D CSG</span>
    </div>
    <div class="top-actions">
      <button class="btn-xs" id="btnSavePreset" data-i18n="btn_save">Save</button>
      <button class="btn-xs" id="btnLoadPreset" data-i18n="btn_load">Load</button>
      <button class="btn-xs" id="btnTheme" title="Toggle Light / Dark Theme">☀️</button>
      <select id="langSel" style="width:auto;padding:4px 7px;font-size:11px">
        <option value="en">EN</option><option value="pt">PT</option><option value="es">ES</option>
        <option value="de">DE</option><option value="fr">FR</option><option value="zh">ZH</option><option value="ja">JA</option>
      </select>
    </div>
  </div>

  <div class="recipes">
    <span class="rlbl" data-i18n="starters">1-Click Starters:</span>
    <button class="pill" data-recipe="flexi_slug" data-i18n="rec_slug">Flexi Slug (X · 6 Segs)</button>
    <button class="pill" data-recipe="flexi_dino" data-i18n="rec_dino">Flexi Dino (X · Mixed)</button>
    <button class="pill" data-recipe="flexi_vertical" data-i18n="rec_vert">Standing Flexi (Z · Vertical)</button>
    <button class="pill" data-recipe="bobble_chibi" data-i18n="rec_chibi">Chibi Bobblehead (S-Spring)</button>
    <button class="pill" data-recipe="bobble_bust" data-i18n="rec_bust">Bust Bobblehead (Helical)</button>
  </div>

  <div class="tabs">
    <button class="tab-btn active" data-tab="flexi" data-i18n="tab_flexi">Auto-Flexi Slicer (3-Axis PIP)</button>
    <button class="tab-btn" data-tab="bobblehead" data-i18n="tab_bobble">STL to Bobblehead Maker</button>
  </div>

  <div class="grid-main">
    <div class="card">
      <div class="card-title">
        <span data-i18n="sec_source">1. Interactive 3D Model &amp; Cut Planes</span>
        <span class="badge" id="meshBadge" data-i18n="badge_starter_slug">Flexi Slug Starter</span>
      </div>
      <div class="dropzone" id="dropzone">
        <strong data-i18n="drop_title">Drop any .STL or .3MF here (or click to browse)</strong>
        <span id="meshStats" data-i18n="drop_sub">100% offline · Real 3D preview · X / Y / Z cuts</span>
        <input type="file" id="fileInp" accept=".stl,.3mf" style="display:none">
      </div>
      <div class="field-grid" style="margin-bottom:6px">
        <div class="field">
          <select id="starterSel">
            <option value="flexi_slug" data-i18n="st_slug">Flexi Slug Starter (112mm)</option>
            <option value="flexi_dino" data-i18n="st_dino">Flexi Dino Silhouette (108mm)</option>
            <option value="bobble_chibi" data-i18n="st_chibi">Chibi Figure Starter (94mm)</option>
            <option value="bobble_bust" data-i18n="st_bust">Classic Bust Starter (104mm)</option>
          </select>
        </div>
        <div class="field">
          <button class="btn-sec" id="btnLoadStarter" style="padding:6px 10px" data-i18n="btn_load_starter">Load Starter</button>
        </div>
      </div>

      <div class="cam-bar">
        <div class="cam-group">
          <button class="btn-xs active" data-cam="iso" data-i18n="cam_iso">3D Orbit</button>
          <button class="btn-xs" data-cam="front" data-i18n="cam_front">Front (X-Z)</button>
          <button class="btn-xs" data-cam="side" data-i18n="cam_side">Side (Y-Z)</button>
          <button class="btn-xs" data-cam="top" data-i18n="cam_top">Top (X-Y)</button>
        </div>
        <span style="font-size:10.5px;color:var(--muted)" id="prevDim">112 × 29.5 × 18.9 mm</span>
      </div>

      <div class="prev-wrap">
        <canvas id="prevCanvas"></canvas>
      </div>
      <div class="prev-legend">
        <span data-i18n="prev_hint">Drag background to orbit · Drag handles to move cuts</span>
        <span>
          <span class="dot" style="background:#10b981"></span><span data-i18n="leg_ok">OK</span>
          <span class="dot" style="background:#f59e0b;margin-left:6px"></span><span data-i18n="leg_thin">Thin</span>
          <span class="dot" style="background:#ef4444;margin-left:6px"></span><span data-i18n="leg_risky">Risky</span>
        </span>
      </div>
      <div class="status warn" id="warnBox" style="display:none;margin-top:6px"></div>
    </div>

    <div class="card">
      <div class="sec active" id="sec-flexi">
        <div class="card-title"><span data-i18n="sec_flexi">2. 3-Axis Articulated Joint Studio</span></div>
        <div class="field-grid cols3">
          <div class="field">
            <label data-i18n="lbl_axis">Cut Axis</label>
            <select id="fx_axis">
              <option value="x" data-i18n="ax_x">Along X (Horizontal)</option>
              <option value="y" data-i18n="ax_y">Along Y (Depth)</option>
              <option value="z" data-i18n="ax_z">Along Z (Vertical)</option>
            </select>
          </div>
          <div class="field">
            <label data-i18n="lbl_segs">Auto Segments</label>
            <input type="number" id="fx_segs" value="6" min="2" max="12" step="1">
          </div>
          <div class="field">
            <label data-i18n="lbl_joint">Default Joint</label>
            <select id="fx_joint">
              <option value="pin_slot" data-i18n="j_pin_slot">Pin-in-Slot</option>
              <option value="chain_link" data-i18n="j_chain_link">Chain-Link</option>
              <option value="ball_socket" data-i18n="j_ball_socket">Ball-in-Socket</option>
              <option value="split_only" data-i18n="j_split_only">Split Only</option>
            </select>
          </div>
        </div>
        <div class="field-grid cols3">
          <div class="field"><label data-i18n="lbl_gap">Cut Gap (mm)</label><input type="number" id="fx_gap" value="1.2" min="0.6" max="2.6" step="0.1"></div>
          <div class="field"><label data-i18n="lbl_clr">PIP Clearance (mm)</label><input type="number" id="fx_clr" value="0.35" min="0.20" max="0.60" step="0.05"></div>
          <div class="field"><label data-i18n="lbl_pin">Pin / Ball Ø (mm)</label><input type="number" id="fx_pin" value="4.0" min="2.4" max="7.0" step="0.2"></div>
        </div>
        <div class="field-grid">
          <div class="field"><label data-i18n="lbl_trim">Flat Bottom Trim (mm)</label><input type="number" id="fx_trim" value="0.4" min="0.0" max="3.0" step="0.2"></div>
          <div class="field" style="justify-content:flex-end">
            <div style="display:flex;gap:5px">
              <button class="btn-xs" id="btnDistribute" style="flex:1;padding:6px" data-i18n="btn_dist">Distribute Evenly</button>
              <button class="btn-xs" id="btnAddCut" style="flex:1;padding:6px;border-color:var(--pri2);color:var(--pri2)" data-i18n="btn_add_cut">+ Add Cut</button>
            </div>
          </div>
        </div>

        <div class="cut-toolbar">
          <span style="font-size:11px;font-weight:700;color:var(--muted);text-transform:uppercase" data-i18n="lbl_per_cut">Per-Cut Joint Placement (Click or Drag in 3D)</span>
          <button class="btn-xs" id="btnApplyAll" data-i18n="btn_apply_all">Apply Joint to All</button>
        </div>
        <div class="cut-list" id="cutList"></div>
        <div class="advisor" id="flexiAdvisor"></div>
      </div>

      <div class="sec" id="sec-bobblehead">
        <div class="card-title"><span data-i18n="sec_bobble">2. Bobblehead Neck Split &amp; Spring</span></div>
        <div class="field" style="margin-bottom:7px">
          <label><span data-i18n="lbl_neck">Neck Cut Height:</span> <strong id="bb_pct_lbl" style="color:var(--pri2)">54%</strong></label>
          <input type="range" id="bb_pct" min="25" max="80" value="54" step="1">
        </div>
        <div class="field-grid cols3">
          <div class="field"><label data-i18n="lbl_tilt">Cut Tilt (°)</label><input type="number" id="bb_tilt" value="0" min="-20" max="20" step="1"></div>
          <div class="field"><label data-i18n="lbl_hscale">Head Scale (×)</label><input type="number" id="bb_scale" value="1.20" min="1.00" max="1.50" step="0.05"></div>
          <div class="field"><label data-i18n="lbl_bclr">PIP Clearance (mm)</label><input type="number" id="bb_clr" value="0.28" min="0.15" max="0.50" step="0.02"></div>
        </div>
        <div class="field" style="margin-bottom:7px">
          <label data-i18n="lbl_spring">Spring Mechanism</label>
          <select id="bb_spr">
            <option value="compliant_s" data-i18n="spr_s">Flat Compliant S-Spring (PLA/PETG Best Durability)</option>
            <option value="helical_coil" data-i18n="spr_helical">3D-Printable Helical Coil Spring</option>
            <option value="metal_socket" data-i18n="spr_metal">Commercial Metal Spring Mounts Only (8-12mm)</option>
          </select>
        </div>
        <div class="field-grid">
          <div class="field"><label data-i18n="lbl_sdia">Cavity Ø (mm)</label><input type="number" id="bb_sdia" value="12.0" min="5.0" max="22.0" step="0.5"></div>
          <div class="field"><label data-i18n="lbl_sdep">Cavity Depth (mm)</label><input type="number" id="bb_sdep" value="12.0" min="5.0" max="24.0" step="0.5"></div>
        </div>
        <div class="advisor" id="bobbleAdvisor"></div>
      </div>

      <div class="est-bar">
        <span id="estText">5 cuts · 6 segments · Adaptive 3D hinges</span>
        <span style="color:var(--ok);font-weight:700" data-i18n="badge_csg">0-Error CSG</span>
      </div>

      <div class="action-bar">
        <button class="btn-pri" id="btnGen3mf" data-i18n="btn_export_3mf">Export Ready-to-Print .3MF</button>
        <button class="btn-sec" id="btnGenStl">STL</button>
      </div>
      <div class="status" id="statusBox" data-i18n="status_ready">Ready. Orbit the 3D model, drag cut planes, or drop any .STL/.3MF.</div>
    </div>
  </div>
</div>

<script>
const INIT_STATE = __INIT_STATE_JSON__;
const I18N = {"en":{"btn_save":"Save","btn_load":"Load","starters":"1-Click Starters:","rec_slug":"Flexi Slug (X · 6 Segs)","rec_dino":"Flexi Dino (X · Mixed)","rec_vert":"Standing Flexi (Z · Vertical)","rec_chibi":"Chibi Bobblehead (S-Spring)","rec_bust":"Bust Bobblehead (Helical)","tab_flexi":"Auto-Flexi Slicer (3-Axis PIP)","tab_bobble":"STL to Bobblehead Maker","sec_source":"1. Interactive 3D Model & Cut Planes","badge_starter_slug":"Flexi Slug Starter","drop_title":"Drop any .STL or .3MF here (or click to browse)","drop_sub":"100% offline · Real 3D preview · X / Y / Z cuts","st_slug":"Flexi Slug Starter (112mm)","st_dino":"Flexi Dino Silhouette (108mm)","st_chibi":"Chibi Figure Starter (94mm)","st_bust":"Classic Bust Starter (104mm)","btn_load_starter":"Load Starter","cam_iso":"3D Orbit","cam_front":"Front (X-Z)","cam_side":"Side (Y-Z)","cam_top":"Top (X-Y)","prev_hint":"Drag background to orbit · Drag handles to move cuts","leg_ok":"OK","leg_thin":"Thin","leg_risky":"Risky","sec_flexi":"2. 3-Axis Articulated Joint Studio","lbl_axis":"Cut Axis","ax_x":"Along X (Horizontal)","ax_y":"Along Y (Depth)","ax_z":"Along Z (Vertical)","lbl_segs":"Auto Segments","lbl_joint":"Default Joint","j_pin_slot":"Pin-in-Slot","j_chain_link":"Chain-Link","j_ball_socket":"Ball-in-Socket","j_split_only":"Split Only","lbl_gap":"Cut Gap (mm)","lbl_clr":"PIP Clearance (mm)","lbl_pin":"Pin / Ball Ø (mm)","lbl_trim":"Flat Bottom Trim (mm)","btn_dist":"Distribute Evenly","btn_add_cut":"+ Add Cut","lbl_per_cut":"Per-Cut Joint Placement (Click or Drag in 3D)","btn_apply_all":"Apply Joint to All","sec_bobble":"2. Bobblehead Neck Split & Spring","lbl_neck":"Neck Cut Height:","lbl_tilt":"Cut Tilt (°)","lbl_hscale":"Head Scale (×)","lbl_bclr":"PIP Clearance (mm)","lbl_spring":"Spring Mechanism","spr_s":"Flat Compliant S-Spring (PLA/PETG Best Durability)","spr_helical":"3D-Printable Helical Coil Spring","spr_metal":"Commercial Metal Spring Mounts Only (8-12mm)","lbl_sdia":"Cavity Ø (mm)","lbl_sdep":"Cavity Depth (mm)","badge_csg":"0-Error CSG","btn_export_3mf":"Export Ready-to-Print .3MF","status_ready":"Ready. Orbit the 3D model, drag cut planes, or drop any .STL/.3MF.","theme_tip":"Toggle Light / Dark Theme","tip_pct":"Position % along axis","tip_del":"Remove cut","w_float":"Float! ","w_gap_float":"Gap/Float! ","w_islands":"Islands! ","w_close":"Close! ","w_tip":"Tip! ","w_thin_bad":"Thin! ","w_thin":"Thin ","r_z_split":"Split Only on Vertical Z-axis leaves the upper body floating disconnected in mid-air — switch to Pin-in-Slot, Chain-Link, or Ball-in-Socket.","r_gap_float":"Crosses {n} separate parts with an empty air gap in the center — hinge will float or pieces will detach!","r_islands":"Crosses {n} disconnected regions — outer fragments will break off floating! Move cut to a single-body zone.","r_close":"Too close to neighbor cut ({d} mm) — segments will merge or break.","r_tip":"Too close to model tip ({p}%) — move inward so the end cap stays solid.","r_thin_bad":"Cross-section ({w}×{h} mm) is too thin for a strong {j} — drag to a thicker area.","r_thin_ok":"Narrow zone ({w}×{h} mm) — adaptive micro-hinge will auto-scale inside the walls.","cut_lbl":"Cut","more_lbl":"more","adv_alert":"Placement Alert: ","adv_adapt":"Adaptive Fit: ","adv_all_ok":"All {n} cuts sit in solid cross-sections ({ax}-axis · {sp} mm span).","bb_thin":"Very thin neck ({w}×{h} mm) at {p}% — consider moving the cut plane to a wider section.","bb_clamp":"Neck width is {nw} mm at {p}% — cavity & spring will auto-clamp to Ø{ms} mm to protect outer walls.","bb_ok":"Solid neck ({w}×{h} mm) at {p}% — Ø{sd} mm cavity fits cleanly.","hud_ax_x":"X-AXIS (HORIZONTAL)","hud_ax_y":"Y-AXIS (DEPTH)","hud_ax_z":"Z-AXIS (VERTICAL)","hud_cuts":"CUTS","hud_neck":"NECK CUT","est_flexi":"{c} cuts · {s} segments · {ax}-axis","est_head":"Head","spr_s_short":"Compliant S-Spring","spr_h_short":"Helical Spring","spr_m_short":"Metal Mounts","msg_max_cuts":"Maximum 11 cuts (12 segments) reached.","msg_reading":"Reading {f} & building 3D preview...","msg_saved":"Preset saved locally.","msg_save_unavail":"Save unavailable in this webview.","msg_no_preset":"No saved preset found.","msg_restored":"Saved preset restored.","msg_load_err":"Could not load saved preset.","msg_running":"Running 3D CSG boolean engine ({fmt})...","msg_load_fail":"Failed to load mesh.","msg_loaded":"Loaded {l} ({t} tris).","msg_gen_fail":"Generation failed.","lbl_tris":"tris","lbl_open_edges":"open edges","lbl_custom_mesh":"Custom Mesh"},"pt":{"btn_save":"Salvar","btn_load":"Carregar","starters":"Starters 1-Clique:","rec_slug":"Lesma Flexi (X · 6 Segs)","rec_dino":"Dino Flexi (X · Misto)","rec_vert":"Flexi em Pé (Z · Vertical)","rec_chibi":"Bobblehead Chibi (Mola S)","rec_bust":"Bobblehead Busto (Espiral)","tab_flexi":"Auto-Flexi 3 Eixos (PIP)","tab_bobble":"STL para Bobblehead","sec_source":"1. Modelo 3D Interativo e Planos de Corte","badge_starter_slug":"Starter Lesma Flexi","drop_title":"Arraste qualquer .STL ou .3MF aqui (ou clique)","drop_sub":"100% offline · Prévia 3D real · Cortes X / Y / Z","st_slug":"Starter Lesma Flexi (112mm)","st_dino":"Silhueta Dino Flexi (108mm)","st_chibi":"Starter Figura Chibi (94mm)","st_bust":"Starter Busto Clássico (104mm)","btn_load_starter":"Carregar Starter","cam_iso":"Órbita 3D","cam_front":"Frente (X-Z)","cam_side":"Lado (Y-Z)","cam_top":"Topo (X-Y)","prev_hint":"Arraste o fundo para girar · Arraste os pinos para mover cortes","leg_ok":"OK","leg_thin":"Fino","leg_risky":"Risco","sec_flexi":"2. Estúdio de Articulações 3 Eixos","lbl_axis":"Eixo de Corte","ax_x":"Ao longo de X (Horizontal)","ax_y":"Ao longo de Y (Profundidade)","ax_z":"Ao longo de Z (Vertical)","lbl_segs":"Auto Segmentos","lbl_joint":"Junta Padrão","j_pin_slot":"Pino-em-Rasgo","j_chain_link":"Elo de Corrente","j_ball_socket":"Esfera-e-Soquete","j_split_only":"Apenas Dividir","lbl_gap":"Folga Corte (mm)","lbl_clr":"Folga PIP (mm)","lbl_pin":"Ø Pino / Esfera (mm)","lbl_trim":"Base Plana (mm)","btn_dist":"Distribuir Igual","btn_add_cut":"+ Add Corte","lbl_per_cut":"Junta por Corte (Clique ou Arraste em 3D)","btn_apply_all":"Aplicar em Todos","sec_bobble":"2. Corte do Pescoço e Mola Bobblehead","lbl_neck":"Altura Corte Pescoço:","lbl_tilt":"Inclinação (°)","lbl_hscale":"Escala Cabeça (×)","lbl_bclr":"Folga PIP (mm)","lbl_spring":"Mecanismo de Mola","spr_s":"Mola S Flexível Plana (Melhor Durabilidade PLA/PETG)","spr_helical":"Mola Espiral Helicoidal 3D","spr_metal":"Apenas Encaixes p/ Mola Metálica (8-12mm)","lbl_sdia":"Ø Cavidade (mm)","lbl_sdep":"Prof. Cavidade (mm)","badge_csg":"CSG 0-Erros","btn_export_3mf":"Exportar .3MF Pronto","status_ready":"Pronto. Gire o modelo 3D, arraste os planos de corte ou solte um .STL/.3MF.","theme_tip":"Alternar Tema Claro / Escuro","tip_pct":"Posição % ao longo do eixo","tip_del":"Remover corte","w_float":"Flutua! ","w_gap_float":"Vão/Flutua! ","w_islands":"Ilhas! ","w_close":"Perto! ","w_tip":"Ponta! ","w_thin_bad":"Fino! ","w_thin":"Fino ","r_z_split":"Apenas Dividir no eixo Z vertical deixa a parte superior flutuando solta — troque para Pino-em-Rasgo, Elo de Corrente ou Esfera-e-Soquete.","r_gap_float":"Cruza {n} partes separadas com vão vazio no centro — a junta vai flutuar ou soltar!","r_islands":"Cruza {n} regiões desconexas — fragmentos externos vão soltar flutuando! Mova o corte para uma zona única.","r_close":"Muito perto do corte vizinho ({d} mm) — os segmentos podem fundir ou quebrar.","r_tip":"Muito perto da extremidade ({p}%) — mova para dentro para manter a ponta sólida.","r_thin_bad":"Seção ({w}×{h} mm) fina demais para {j} resistente — arraste para uma área mais espessa.","r_thin_ok":"Zona estreita ({w}×{h} mm) — micro-junta adaptativa será ajustada automaticamente dentro das paredes.","cut_lbl":"Corte","more_lbl":"mais","adv_alert":"Alerta de Posição: ","adv_adapt":"Ajuste Adaptativo: ","adv_all_ok":"Todos os {n} cortes estão em seções sólidas (eixo {ax} · vão de {sp} mm).","bb_thin":"Pescoço muito fino ({w}×{h} mm) em {p}% — considere mover o plano de corte para uma seção mais larga.","bb_clamp":"Largura do pescoço é {nw} mm em {p}% — cavidade e mola serão limitadas a Ø{ms} mm para proteger as paredes.","bb_ok":"Pescoço sólido ({w}×{h} mm) em {p}% — cavidade Ø{sd} mm encaixa perfeitamente.","hud_ax_x":"EIXO X (HORIZONTAL)","hud_ax_y":"EIXO Y (PROFUNDIDADE)","hud_ax_z":"EIXO Z (VERTICAL)","hud_cuts":"CORTES","hud_neck":"CORTE PESCOÇO","est_flexi":"{c} cortes · {s} segmentos · eixo {ax}","est_head":"Cabeça","spr_s_short":"Mola S Flexível","spr_h_short":"Mola Helicoidal","spr_m_short":"Encaixe Metálico","msg_max_cuts":"Máximo de 11 cortes (12 segmentos) atingido.","msg_reading":"Lendo {f} e gerando prévia 3D...","msg_saved":"Preset salvo localmente.","msg_save_unavail":"Salvar indisponível nesta janela.","msg_no_preset":"Nenhum preset salvo encontrado.","msg_restored":"Preset salvo restaurado.","msg_load_err":"Não foi possível carregar o preset salvo.","msg_running":"Executando motor booleano CSG 3D ({fmt})...","msg_load_fail":"Falha ao carregar malha.","msg_loaded":"Carregado {l} ({t} triângulos).","msg_gen_fail":"Falha na geração.","lbl_tris":"triângulos","lbl_open_edges":"arestas abertas","lbl_custom_mesh":"Malha Personalizada"},"es":{"btn_save":"Guardar","btn_load":"Cargar","starters":"Starters 1-Clic:","rec_slug":"Babosa Flexi (X · 6 Segs)","rec_dino":"Dino Flexi (X · Mixto)","rec_vert":"Flexi Vertical (Z)","rec_chibi":"Bobblehead Chibi (Resorte S)","rec_bust":"Bobblehead Busto (Helicoidal)","tab_flexi":"Auto-Flexi 3 Ejes (PIP)","tab_bobble":"STL a Bobblehead","sec_source":"1. Modelo 3D Interactivo y Cortes","badge_starter_slug":"Starter Babosa Flexi","drop_title":"Arrastra cualquier .STL o .3MF aquí (o haz clic)","drop_sub":"100% offline · Vista 3D real · Cortes X / Y / Z","st_slug":"Starter Babosa Flexi (112mm)","st_dino":"Silueta Dino Flexi (108mm)","st_chibi":"Starter Figura Chibi (94mm)","st_bust":"Starter Busto Clásico (104mm)","btn_load_starter":"Cargar Starter","cam_iso":"Órbita 3D","cam_front":"Frontal (X-Z)","cam_side":"Lateral (Y-Z)","cam_top":"Superior (X-Y)","prev_hint":"Arrastra el fondo para girar · Arrastra los tiradores para mover cortes","leg_ok":"OK","leg_thin":"Delgado","leg_risky":"Riesgo","sec_flexi":"2. Estudio de Articulaciones 3 Ejes","lbl_axis":"Eje de Corte","ax_x":"A lo largo de X (Horizontal)","ax_y":"A lo largo de Y (Profundidad)","ax_z":"A lo largo de Z (Vertical)","lbl_segs":"Auto Segmentos","lbl_joint":"Junta Base","j_pin_slot":"Pasador-Ranura","j_chain_link":"Eslabón","j_ball_socket":"Rótula Esférica","j_split_only":"Solo Dividir","lbl_gap":"Hueco Corte (mm)","lbl_clr":"Holgura PIP (mm)","lbl_pin":"Ø Pin / Bola (mm)","lbl_trim":"Base Plana (mm)","btn_dist":"Distribuir Igual","btn_add_cut":"+ Añadir Corte","lbl_per_cut":"Junta por Corte (Clic o Arrastrar en 3D)","btn_apply_all":"Aplicar a Todos","sec_bobble":"2. Corte de Cuello y Resorte","lbl_neck":"Altura de Corte:","lbl_tilt":"Inclinación (°)","lbl_hscale":"Escala Cabeza (×)","lbl_bclr":"Holgura PIP (mm)","lbl_spring":"Tipo de Resorte","spr_s":"Resorte S Flexible Plano (Máxima Durabilidad PLA/PETG)","spr_helical":"Resorte Helicoidal Imprimible 3D","spr_metal":"Solo Soportes p/ Resorte Metálico (8-12mm)","lbl_sdia":"Ø Cavidad (mm)","lbl_sdep":"Prof. Cavidad (mm)","badge_csg":"CSG 0-Errores","btn_export_3mf":"Exportar .3MF Listo","status_ready":"Listo. Gira el modelo 3D, arrastra los cortes o suelta un .STL/.3MF.","theme_tip":"Cambiar Tema Claro / Oscuro","tip_pct":"Posición % a lo largo del eje","tip_del":"Eliminar corte","w_float":"¡Flota! ","w_gap_float":"¡Hueco! ","w_islands":"¡Islas! ","w_close":"¡Cerca! ","w_tip":"¡Punta! ","w_thin_bad":"¡Fino! ","w_thin":"Fino ","r_z_split":"Solo Dividir en el eje Z vertical deja la parte superior flotando — cambia a Pasador-Ranura, Eslabón o Rótula.","r_gap_float":"Cruza {n} partes separadas con hueco vacío en el centro — ¡la bisagra flotará o se soltará!","r_islands":"Cruza {n} regiones desconectadas — ¡los fragmentos externos se desprenderán! Mueve el corte a una zona sólida.","r_close":"Muy cerca del corte vecino ({d} mm) — los segmentos se fusionarán o romperán.","r_tip":"Muy cerca del extremo ({p}%) — muévelo hacia adentro para mantener la punta sólida.","r_thin_bad":"Sección ({w}×{h} mm) demasiado fina para {j} — arrastra a una zona más gruesa.","r_thin_ok":"Zona estrecha ({w}×{h} mm) — micro-bisagra adaptativa se ajustará dentro de las paredes.","cut_lbl":"Corte","more_lbl":"más","adv_alert":"Alerta de Posición: ","adv_adapt":"Ajuste Adaptativo: ","adv_all_ok":"Los {n} cortes están en secciones sólidas (eje {ax} · rango de {sp} mm).","bb_thin":"Cuello muy fino ({w}×{h} mm) en {p}% — mueve el plano de corte a una zona más ancha.","bb_clamp":"Ancho del cuello {nw} mm en {p}% — cavidad y resorte se ajustarán a Ø{ms} mm para proteger las paredes.","bb_ok":"Cuello sólido ({w}×{h} mm) en {p}% — cavidad Ø{sd} mm encaja perfectamente.","hud_ax_x":"EJE X (HORIZONTAL)","hud_ax_y":"EJE Y (PROFUNDIDAD)","hud_ax_z":"EJE Z (VERTICAL)","hud_cuts":"CORTES","hud_neck":"CORTE CUELLO","est_flexi":"{c} cortes · {s} segmentos · eje {ax}","est_head":"Cabeza","spr_s_short":"Resorte S","spr_h_short":"Resorte Helicoidal","spr_m_short":"Soporte Metálico","msg_max_cuts":"Máximo de 11 cortes (12 segmentos) alcanzado.","msg_reading":"Leyendo {f} y generando vista 3D...","msg_saved":"Preset guardado localmente.","msg_save_unavail":"Guardado no disponible en esta ventana.","msg_no_preset":"No se encontró ningún preset guardado.","msg_restored":"Preset restaurado.","msg_load_err":"No se pudo cargar el preset.","msg_running":"Ejecutando motor CSG 3D ({fmt})...","msg_load_fail":"Error al cargar la malla.","msg_loaded":"Cargado {l} ({t} triángulos).","msg_gen_fail":"Error en la generación.","lbl_tris":"triángulos","lbl_open_edges":"aristas abiertas","lbl_custom_mesh":"Malla Personalizada"},"de":{"btn_save":"Speichern","btn_load":"Laden","starters":"1-Klick-Vorlagen:","rec_slug":"Flexi-Schnecke (X · 6 Segs)","rec_dino":"Flexi-Dino (X · Gemischt)","rec_vert":"Stehender Flexi (Z · Vertikal)","rec_chibi":"Chibi-Wackelkopf (S-Feder)","rec_bust":"Büsten-Wackelkopf (Spirale)","tab_flexi":"3-Achsen Auto-Flexi (PIP)","tab_bobble":"STL zu Wackelkopf","sec_source":"1. Interaktives 3D-Modell & Schnitte","badge_starter_slug":"Flexi-Schnecke Vorlage","drop_title":".STL oder .3MF hier ablegen (oder klicken)","drop_sub":"100% offline · Echte 3D-Vorschau · X / Y / Z-Schnitte","st_slug":"Flexi-Schnecke Vorlage (112mm)","st_dino":"Flexi-Dino Silhouette (108mm)","st_chibi":"Chibi-Figur Vorlage (94mm)","st_bust":"Klassische Büste Vorlage (104mm)","btn_load_starter":"Vorlage laden","cam_iso":"3D-Orbit","cam_front":"Vorne (X-Z)","cam_side":"Seite (Y-Z)","cam_top":"Oben (X-Y)","prev_hint":"Hintergrund ziehen zum Drehen · Griffe ziehen für Schnitte","leg_ok":"OK","leg_thin":"Dünn","leg_risky":"Riskant","sec_flexi":"2. 3-Achsen Gelenk-Studio","lbl_axis":"Schnittachse","ax_x":"Entlang X (Horizontal)","ax_y":"Entlang Y (Tiefe)","ax_z":"Entlang Z (Vertikal)","lbl_segs":"Auto-Segmente","lbl_joint":"Standard-Gelenk","j_pin_slot":"Stift-in-Schlitz","j_chain_link":"Kettenglied","j_ball_socket":"Kugelgelenk","j_split_only":"Nur Teilen","lbl_gap":"Schnittspalt (mm)","lbl_clr":"PIP-Spiel (mm)","lbl_pin":"Pin / Kugel Ø (mm)","lbl_trim":"Flacher Boden (mm)","btn_dist":"Gleichmäßig verteilen","btn_add_cut":"+ Schnitt","lbl_per_cut":"Gelenk pro Schnitt (Klick/Ziehen in 3D)","btn_apply_all":"Auf alle anwenden","sec_bobble":"2. Hals-Schnitt & Feder","lbl_neck":"Halsschnitt-Höhe:","lbl_tilt":"Neigung (°)","lbl_hscale":"Kopfskala (×)","lbl_bclr":"PIP-Spiel (mm)","lbl_spring":"Federmechanismus","spr_s":"Flache S-Biegefeder (Beste Haltbarkeit PLA/PETG)","spr_helical":"3D-druckbare Spiralfeder","spr_metal":"Nur Halterungen für Metallfeder (8-12mm)","lbl_sdia":"Buchse Ø (mm)","lbl_sdep":"Tiefe (mm)","badge_csg":"0-Fehler CSG","btn_export_3mf":"Druckfertiges .3MF","status_ready":"Bereit. 3D-Modell drehen, Schnittebenen ziehen oder .STL/.3MF ablegen.","theme_tip":"Helles / Dunkles Design wechseln","tip_pct":"Position % entlang der Achse","tip_del":"Schnitt entfernen","w_float":"Schwebt! ","w_gap_float":"Lücke! ","w_islands":"Inseln! ","w_close":"Zu nah! ","w_tip":"Spitze! ","w_thin_bad":"Dünn! ","w_thin":"Dünn ","r_z_split":"Nur Teilen auf der Z-Achse lässt den Oberkörper schweben — wähle Stift-in-Schlitz, Kettenglied oder Kugelgelenk.","r_gap_float":"Kreuzt {n} getrennte Teile mit Luftspalt in der Mitte — Gelenk schwebt oder Teile lösen sich!","r_islands":"Kreuzt {n} getrennte Bereiche — äußere Fragmente brechen ab! Schnitt in eine durchgehende Zone verschieben.","r_close":"Zu nah am Nachbarschnitt ({d} mm) — Segmente verschmelzen oder brechen.","r_tip":"Zu nah am Modellende ({p}%) — nach innen verschieben für stabile Kappe.","r_thin_bad":"Querschnitt ({w}×{h} mm) zu dünn für stabiles {j} — in dickeren Bereich ziehen.","r_thin_ok":"Schmale Zone ({w}×{h} mm) — adaptives Mikro-Gelenk skaliert automatisch in den Wänden.","cut_lbl":"Schnitt","more_lbl":"weitere","adv_alert":"Positions-Warnung: ","adv_adapt":"Adaptive Anpassung: ","adv_all_ok":"Alle {n} Schnitte liegen in massiven Querschnitten ({ax}-Achse · {sp} mm).","bb_thin":"Sehr dünner Hals ({w}×{h} mm) bei {p}% — Schnittebene in breiteren Bereich verschieben.","bb_clamp":"Halsbreite {nw} mm bei {p}% — Buchse & Feder werden auf Ø{ms} mm begrenzt zum Wandschutz.","bb_ok":"Stabiler Hals ({w}×{h} mm) bei {p}% — Buchse Ø{sd} mm passt sauber.","hud_ax_x":"X-ACHSE (HORIZONTAL)","hud_ax_y":"Y-ACHSE (TIEFE)","hud_ax_z":"Z-ACHSE (VERTIKAL)","hud_cuts":"SCHNITTE","hud_neck":"HALSSCHNITT","est_flexi":"{c} Schnitte · {s} Segmente · {ax}-Achse","est_head":"Kopf","spr_s_short":"S-Biegefeder","spr_h_short":"Spiralfeder","spr_m_short":"Metall-Halter","msg_max_cuts":"Maximal 11 Schnitte (12 Segmente) erreicht.","msg_reading":"Lese {f} und erstelle 3D-Vorschau...","msg_saved":"Preset lokal gespeichert.","msg_save_unavail":"Speichern in dieser Ansicht nicht verfügbar.","msg_no_preset":"Kein gespeichertes Preset gefunden.","msg_restored":"Preset wiederhergestellt.","msg_load_err":"Preset konnte nicht geladen werden.","msg_running":"Starte 3D-CSG-Engine ({fmt})...","msg_load_fail":"Mesh konnte nicht geladen werden.","msg_loaded":"Geladen: {l} ({t} Dreiecke).","msg_gen_fail":"Erzeugung fehlgeschlagen.","lbl_tris":"Dreiecke","lbl_open_edges":"offene Kanten","lbl_custom_mesh":"Eigenes Mesh"},"fr":{"btn_save":"Sauver","btn_load":"Charger","starters":"Modèles 1-Clic:","rec_slug":"Limace Flexi (X · 6 Segs)","rec_dino":"Dino Flexi (X · Mixte)","rec_vert":"Flexi Debout (Z · Vertical)","rec_chibi":"Bobblehead Chibi (Ressort S)","rec_bust":"Bobblehead Buste (Hélice)","tab_flexi":"Auto-Flexi 3 Axes (PIP)","tab_bobble":"STL en Bobblehead","sec_source":"1. Modèle 3D Interactif & Coupes","badge_starter_slug":"Modèle Limace Flexi","drop_title":"Déposez un .STL ou .3MF ici (ou cliquez)","drop_sub":"100% hors-ligne · Aperçu 3D réel · Coupes X / Y / Z","st_slug":"Modèle Limace Flexi (112mm)","st_dino":"Silhouette Dino Flexi (108mm)","st_chibi":"Modèle Figurine Chibi (94mm)","st_bust":"Modèle Buste Classique (104mm)","btn_load_starter":"Charger Modèle","cam_iso":"Orbite 3D","cam_front":"Face (X-Z)","cam_side":"Côté (Y-Z)","cam_top":"Dessus (X-Y)","prev_hint":"Glisser le fond pour pivoter · Glisser les poignées pour couper","leg_ok":"OK","leg_thin":"Fin","leg_risky":"Risqué","sec_flexi":"2. Studio d'Articulations 3 Axes","lbl_axis":"Axe de Coupe","ax_x":"Selon X (Horizontal)","ax_y":"Selon Y (Profondeur)","ax_z":"Selon Z (Vertical)","lbl_segs":"Auto Segments","lbl_joint":"Joint par Défaut","j_pin_slot":"Pivot-Rainure","j_chain_link":"Maillon","j_ball_socket":"Rotule","j_split_only":"Couper Seulement","lbl_gap":"Jeu Coupe (mm)","lbl_clr":"Jeu PIP (mm)","lbl_pin":"Ø Pivot / Bille (mm)","lbl_trim":"Base Plate (mm)","btn_dist":"Répartir","btn_add_cut":"+ Coupe","lbl_per_cut":"Joint par Coupe (Clic ou Glisser en 3D)","btn_apply_all":"Appliquer à Tous","sec_bobble":"2. Coupe du Cou & Ressort","lbl_neck":"Hauteur Coupe:","lbl_tilt":"Inclinaison (°)","lbl_hscale":"Échelle Tête (×)","lbl_bclr":"Jeu PIP (mm)","lbl_spring":"Mécanisme Ressort","spr_s":"Ressort S Plat Souple (Meilleure Durabilité PLA/PETG)","spr_helical":"Ressort Hélicoïdal Imprimable 3D","spr_metal":"Supports Ressort Métal Uniquement (8-12mm)","lbl_sdia":"Ø Cavité (mm)","lbl_sdep":"Profondeur (mm)","badge_csg":"CSG 0-Erreur","btn_export_3mf":"Exporter .3MF Prêt","status_ready":"Prêt. Pivotez le modèle 3D, déplacez les coupes ou déposez un .STL/.3MF.","theme_tip":"Basculer Thème Clair / Sombre","tip_pct":"Position % sur l'axe","tip_del":"Supprimer la coupe","w_float":"Flotte ! ","w_gap_float":"Vide ! ","w_islands":"Îlots ! ","w_close":"Proche ! ","w_tip":"Bord ! ","w_thin_bad":"Fin ! ","w_thin":"Fin ","r_z_split":"Couper Seulement sur l'axe Z vertical laisse le haut flotter — choisissez Pivot-Rainure, Maillon ou Rotule.","r_gap_float":"Traverse {n} parties séparées avec un vide au centre — l'articulation flottera ou se détachera !","r_islands":"Traverse {n} régions séparées — les fragments externes se détacheront ! Déplacez vers une zone pleine.","r_close":"Trop proche de la coupe voisine ({d} mm) — les segments vont fusionner ou casser.","r_tip":"Trop proche de l'extrémité ({p}%) — déplacez vers l'intérieur.","r_thin_bad":"Section ({w}×{h} mm) trop fine pour {j} — glissez vers une zone plus épaisse.","r_thin_ok":"Zone étroite ({w}×{h} mm) — micro-charnière adaptative ajustée automatiquement.","cut_lbl":"Coupe","more_lbl":"de plus","adv_alert":"Alerte Placement : ","adv_adapt":"Ajustement Adaptatif : ","adv_all_ok":"Les {n} coupes reposent dans des sections pleines (axe {ax} · {sp} mm).","bb_thin":"Cou très fin ({w}×{h} mm) à {p}% — déplacez la coupe vers une section plus large.","bb_clamp":"Largeur du cou {nw} mm à {p}% — cavité & ressort limités à Ø{ms} mm pour protéger les parois.","bb_ok":"Cou solide ({w}×{h} mm) à {p}% — cavité Ø{sd} mm parfaitement adaptée.","hud_ax_x":"AXE X (HORIZONTAL)","hud_ax_y":"AXE Y (PROFONDEUR)","hud_ax_z":"AXE Z (VERTICAL)","hud_cuts":"COUPES","hud_neck":"COUPE COU","est_flexi":"{c} coupes · {s} segments · axe {ax}","est_head":"Tête","spr_s_short":"Ressort S","spr_h_short":"Ressort Hélicoïdal","spr_m_short":"Supports Métal","msg_max_cuts":"Maximum de 11 coupes (12 segments) atteint.","msg_reading":"Lecture de {f} et aperçu 3D...","msg_saved":"Préréglage enregistré.","msg_save_unavail":"Enregistrement indisponible dans cette vue.","msg_no_preset":"Aucun préréglage trouvé.","msg_restored":"Préréglage restauré.","msg_load_err":"Impossible de charger le préréglage.","msg_running":"Exécution du moteur CSG 3D ({fmt})...","msg_load_fail":"Échec du chargement du maillage.","msg_loaded":"Chargé : {l} ({t} triangles).","msg_gen_fail":"Échec de la génération.","lbl_tris":"triangles","lbl_open_edges":"arêtes ouvertes","lbl_custom_mesh":"Maillage Perso"},"zh":{"btn_save":"保存","btn_load":"加载","starters":"一键模板:","rec_slug":"关节鼻涕虫 (X · 6段)","rec_dino":"关节恐龙 (X · 混合)","rec_vert":"站立关节 (Z · 垂直)","rec_chibi":"Q版摇头公仔 (S弹簧)","rec_bust":"半身像摇头公仔 (螺旋)","tab_flexi":"三轴自动关节切片 (PIP)","tab_bobble":"STL 转摇头公仔","sec_source":"1. 交互式 3D 模型与切面","badge_starter_slug":"关节鼻涕虫模板","drop_title":"拖放 .STL 或 .3MF 文件到此处（或点击浏览）","drop_sub":"100% 离线 · 实时 3D 预览 · X / Y / Z 切割","st_slug":"关节鼻涕虫模板 (112mm)","st_dino":"关节恐龙剪影 (108mm)","st_chibi":"Q版人偶模板 (94mm)","st_bust":"经典半身像模板 (104mm)","btn_load_starter":"加载模板","cam_iso":"3D 旋转","cam_front":"正视 (X-Z)","cam_side":"侧视 (Y-Z)","cam_top":"顶视 (X-Y)","prev_hint":"拖动背景旋转 · 拖动控制点移动切面","leg_ok":"良好","leg_thin":"偏薄","leg_risky":"风险","sec_flexi":"2. 三轴关节工作室","lbl_axis":"切割轴","ax_x":"沿 X 轴（水平）","ax_y":"沿 Y 轴（纵深）","ax_z":"沿 Z 轴（垂直）","lbl_segs":"自动段数","lbl_joint":"默认关节","j_pin_slot":"销槽铰链","j_chain_link":"链环关节","j_ball_socket":"球窝关节","j_split_only":"仅分割","lbl_gap":"切缝 (mm)","lbl_clr":"间隙 (mm)","lbl_pin":"轴/球径 (mm)","lbl_trim":"平底修剪 (mm)","btn_dist":"均匀分布","btn_add_cut":"+ 添加切面","lbl_per_cut":"单切面关节配置（点击或 3D 拖动）","btn_apply_all":"应用到全部","sec_bobble":"2. 颈部切割与弹簧","lbl_neck":"颈部切割高度:","lbl_tilt":"倾角 (°)","lbl_hscale":"头部缩放 (×)","lbl_bclr":"间隙 (mm)","lbl_spring":"弹簧机构","spr_s":"扁平柔顺 S 型弹簧（PLA/PETG 最佳耐用度）","spr_helical":"3D 可打印螺旋弹簧","spr_metal":"仅商用金属弹簧安装座 (8-12mm)","lbl_sdia":"孔径 (mm)","lbl_sdep":"孔深 (mm)","badge_csg":"零误差 CSG","btn_export_3mf":"导出即打 .3MF","status_ready":"就绪。旋转 3D 模型、拖动切面或拖入 .STL/.3MF 文件。","theme_tip":"切换浅色 / 深色主题","tip_pct":"沿轴位置百分比","tip_del":"删除切面","w_float":"悬空! ","w_gap_float":"空隙! ","w_islands":"孤岛! ","w_close":"过近! ","w_tip":"端部! ","w_thin_bad":"过薄! ","w_thin":"偏薄 ","r_z_split":"垂直 Z 轴选择“仅分割”会让上半身悬空脱离 — 请切换为销槽、链环或球窝关节。","r_gap_float":"切面穿过 {n} 个分离部分且中心为空隙 — 关节将悬空或脱落！","r_islands":"切面穿过 {n} 个不相连区域 — 外侧碎片将脱落！请移至单一实体区域。","r_close":"与相邻切面过近（{d} mm）— 分段可能粘连或断裂。","r_tip":"过于靠近模型端部（{p}%）— 请向内移动以保持端部牢固。","r_thin_bad":"截面（{w}×{h} mm）过薄，无法容纳牢固的{j} — 请移至更厚区域。","r_thin_ok":"较窄区域（{w}×{h} mm）— 自适应微型关节将自动缩放适配壁厚。","cut_lbl":"切面","more_lbl":"项更多","adv_alert":"位置警告：","adv_adapt":"自适应适配：","adv_all_ok":"全部 {n} 个切面均位于实体截面内（{ax} 轴 · 跨度 {sp} mm）。","bb_thin":"{p}% 处颈部过细（{w}×{h} mm）— 建议将切面移至更宽区域。","bb_clamp":"{p}% 处颈宽 {nw} mm — 孔洞与弹簧将自动限制为 Ø{ms} mm 以保护外壁。","bb_ok":"{p}% 处颈部实体良好（{w}×{h} mm）— Ø{sd} mm 孔位匹配完美。","hud_ax_x":"X 轴（水平）","hud_ax_y":"Y 轴（纵深）","hud_ax_z":"Z 轴（垂直）","hud_cuts":"切面","hud_neck":"颈部切面","est_flexi":"{c} 个切面 · {s} 段 · {ax} 轴","est_head":"头部","spr_s_short":"S型柔顺弹簧","spr_h_short":"螺旋弹簧","spr_m_short":"金属弹簧座","msg_max_cuts":"已达上限 11 个切面（12 段）。","msg_reading":"正在读取 {f} 并生成 3D 预览...","msg_saved":"预设已本地保存。","msg_save_unavail":"当前视图不支持保存。","msg_no_preset":"未找到已保存的预设。","msg_restored":"已恢复保存的预设。","msg_load_err":"无法加载预设。","msg_running":"正在运行 3D CSG 布尔引擎 ({fmt})...","msg_load_fail":"加载网格失败。","msg_loaded":"已加载 {l}（{t} 三角面）。","msg_gen_fail":"生成失败。","lbl_tris":"三角面","lbl_open_edges":"开放边","lbl_custom_mesh":"自定义网格"},"ja":{"btn_save":"保存","btn_load":"読込","starters":"ワンクリック:","rec_slug":"フレキシナメクジ (X · 6分割)","rec_dino":"フレキシ恐竜 (X · 複合)","rec_vert":"直立フレキシ (Z · 縦)","rec_chibi":"ちびボブルヘッド (Sバネ)","rec_bust":"胸像ボブルヘッド (螺旋)","tab_flexi":"3軸オートフレキシ (PIP)","tab_bobble":"ボブルヘッド作成","sec_source":"1. 3Dモデル＆カット面","badge_starter_slug":"フレキシナメクジ雛形","drop_title":".STL または .3MF をドロップ（またはクリック）","drop_sub":"100%オフライン · リアルタイム3D · X / Y / Zカット","st_slug":"フレキシナメクジ (112mm)","st_dino":"フレキシ恐竜 (108mm)","st_chibi":"ちびフィギュア (94mm)","st_bust":"クラシック胸像 (104mm)","btn_load_starter":"雛形読込","cam_iso":"3D回転","cam_front":"正面 (X-Z)","cam_side":"側面 (Y-Z)","cam_top":"上面 (X-Y)","prev_hint":"背景ドラッグで回転 · ハンドルでカット面を移動","leg_ok":"OK","leg_thin":"薄い","leg_risky":"注意","sec_flexi":"2. 3軸ジョイントスタジオ","lbl_axis":"カット軸","ax_x":"X軸に沿う（水平）","ax_y":"Y軸に沿う（奥行）","ax_z":"Z軸に沿う（垂直）","lbl_segs":"自動分割数","lbl_joint":"標準ジョイント","j_pin_slot":"ピン＆スロット","j_chain_link":"チェーンリンク","j_ball_socket":"ボールジョイント","j_split_only":"分割のみ","lbl_gap":"カット隙間 (mm)","lbl_clr":"クリアランス (mm)","lbl_pin":"ピン/球 Ø (mm)","lbl_trim":"底面カット (mm)","btn_dist":"均等配置","btn_add_cut":"+ カット追加","lbl_per_cut":"カット別ジョイント設定（3Dでクリック/ドラッグ）","btn_apply_all":"全てに適用","sec_bobble":"2. 首カット＆スプリング","lbl_neck":"首カット高さ:","lbl_tilt":"傾斜 (°)","lbl_hscale":"頭スケール (×)","lbl_bclr":"クリアランス (mm)","lbl_spring":"スプリング種類","spr_s":"平面S字コンプライアントバネ（PLA/PETG最適）","spr_helical":"3Dプリント螺旋スプリング","spr_metal":"市販金属バネ用ソケットのみ (8-12mm)","lbl_sdia":"穴径 (mm)","lbl_sdep":"深さ (mm)","badge_csg":"エラー0 CSG","btn_export_3mf":".3MF を出力","status_ready":"準備完了。3Dモデルを回転、カット面をドラッグ、または .STL/.3MF をドロップしてください。","theme_tip":"ライト / ダークテーマ切替","tip_pct":"軸に沿った位置 (%)","tip_del":"カットを削除","w_float":"浮遊! ","w_gap_float":"空隙! ","w_islands":"分離! ","w_close":"近すぎ! ","w_tip":"端部! ","w_thin_bad":"薄すぎ! ","w_thin":"薄い ","r_z_split":"垂直Z軸で「分割のみ」にすると上部が宙に浮きます — ピン＆スロット、チェーン、ボールに変更してください。","r_gap_float":"中央に隙間のある{n}個の分離パーツを横断しています — ジョイントが浮くか外れます！","r_islands":"{n}個の分離領域を横断しています — 外側の破片が外れます！単一ボディ部へ移動してください。","r_close":"隣のカットに近すぎます（{d} mm）— セグメントが癒着または破損します。","r_tip":"モデル先端に近すぎます（{p}%）— 内側へ移動してください。","r_thin_bad":"断面（{w}×{h} mm）が{j}には薄すぎます — より厚い領域へ移動してください。","r_thin_ok":"狭い領域（{w}×{h} mm）— 適応マイクロヒンジが自動で壁内に収まります。","cut_lbl":"カット","more_lbl":"件他","adv_alert":"配置警告: ","adv_adapt":"自動調整: ","adv_all_ok":"全 {n} カットが安定した断面に配置されています（{ax}軸 · {sp} mm）。","bb_thin":"{p}% の首が細すぎます（{w}×{h} mm）— より太い位置へカット面を移動してください。","bb_clamp":"{p}% の首幅は {nw} mm — 外壁保護のため穴とバネを Ø{ms} mm に自動制限します。","bb_ok":"{p}% の首断面は良好（{w}×{h} mm）— Ø{sd} mm ソケットが綺麗に収まります。","hud_ax_x":"X軸（水平）","hud_ax_y":"Y軸（奥行）","hud_ax_z":"Z軸（垂直）","hud_cuts":"カット","hud_neck":"首カット","est_flexi":"{c} カット · {s} 分割 · {ax}軸","est_head":"頭部","spr_s_short":"S字バネ","spr_h_short":"螺旋バネ","spr_m_short":"金属バネ座","msg_max_cuts":"最大11カット（12分割）に達しました。","msg_reading":"{f} を読込中（3Dプレビュー生成）...","msg_saved":"プリセットをローカル保存しました。","msg_save_unavail":"このビューでは保存できません。","msg_no_preset":"保存されたプリセットがありません。","msg_restored":"プリセットを復元しました。","msg_load_err":"プリセットを読み込めませんでした。","msg_running":"3D CSGエンジン実行中 ({fmt})...","msg_load_fail":"メッシュの読込に失敗しました。","msg_loaded":"読込完了: {l}（{t} ポリゴン）。","msg_gen_fail":"生成に失敗しました。","lbl_tris":"ポリゴン","lbl_open_edges":"開放エッジ","lbl_custom_mesh":"カスタムメッシュ"}};

const JOINT_LABELS = {
  pin_slot: "Pin-Slot",
  chain_link: "Chain-Link",
  ball_socket: "Ball-Socket",
  split_only: "Split Only"
};

let activeTab = "flexi";
let currentPreview = INIT_STATE.preview || { size: [112, 29.5, 18.9], mesh3d: { v: [], f: [] }, profiles: { x: [], y: [], z: [] } };
let cuts = [];
let selectedCut = -1;

let camMode = "iso";
let camYaw = -0.52, camPitch = 0.34;
let draggingMode = null;
let dragCutIdx = -1;
let lastMouse = { x: 0, y: 0 };
let projectedHandles = [];
let projectedNeck = { sy: 0, z0y: 0, z1y: 0 };

function post(obj) {
  const s = JSON.stringify(obj);
  if (window.orca && typeof window.orca.postMessage === "function") window.orca.postMessage(s);
  else if (window.chrome && window.chrome.webview) window.chrome.webview.postMessage(s);
  else if (window.parent && window.parent !== window) window.parent.postMessage(s, "*");
}

let curLang = "en";
function tr(k, vars) {
  let s = (I18N[curLang] && I18N[curLang][k]) || (I18N.en && I18N.en[k]) || k;
  if (vars) { for (const vk in vars) s = s.split("{" + vk + "}").join(String(vars[vk])); }
  return s;
}
function jointLabel(st) { return tr("j_" + st); }
function applyLang(lang) {
  curLang = I18N[lang] ? lang : "en";
  const dict = I18N[curLang];
  document.querySelectorAll("[data-i18n]").forEach(el => {
    const k = el.getAttribute("data-i18n");
    const v = (dict && dict[k]) || (I18N.en && I18N.en[k]);
    if (v) el.textContent = v;
  });
  const bt = document.getElementById("btnTheme");
  if (bt) bt.title = tr("theme_tip");
  if (cuts && cuts.length) renderCutList();
  drawViewport();
}

function setStatus(msg, cls) {
  const b = document.getElementById("statusBox");
  b.className = "status" + (cls ? " " + cls : "");
  b.textContent = msg;
}

function distributeCuts(nSegs, style) {
  const n = Math.max(2, Math.min(12, +nSegs || 6));
  const st = style || document.getElementById("fx_joint").value || "pin_slot";
  cuts = [];
  for (let i = 0; i < n - 1; i++) {
    const pct = n === 2 ? 50 : +(14 + (72 * i) / (n - 2)).toFixed(1);
    cuts.push({ pct, style: st });
  }
  selectedCut = cuts.length ? 0 : -1;
  renderCutList();
  drawViewport();
}

function sampleCrossSection(axis, pct) {
  const sz = currentPreview.size || [100, 30, 30];
  const prof = (currentPreview.profiles && currentPreview.profiles[axis]) || [];
  const span = axis === "x" ? sz[0] : (axis === "y" ? sz[1] : sz[2]);
  const uPos = (pct / 100) * span;
  if (!prof.length) {
    const w = axis === "x" ? sz[1] : sz[0];
    const h = axis === "z" ? sz[1] : sz[2];
    return { uPos, w, h, o1Mid: 0, o2Mid: 0 };
  }
  let minW = 9999, minH = 9999, maxIslands = 1, centerSolid = 1, best = prof[0], bestD = 9999;
  for (let i = 0; i < prof.length; i++) {
    const p = prof[i];
    const d = Math.abs(p[0] - uPos);
    if (d < bestD) { bestD = d; best = p; }
    if (d <= Math.max(2.6, span * 0.035)) {
      const bw = Math.max(0.5, p[2] - p[1]);
      const bh = Math.max(0.5, p[4] - p[3]);
      if (bw < minW) minW = bw;
      if (bh < minH) minH = bh;
      const isl = p.length > 5 ? p[5] : 1;
      const csol = p.length > 6 ? p[6] : 1;
      if (isl > maxIslands) maxIslands = isl;
      if (csol === 0) centerSolid = 0;
    }
  }
  if (minW > 9000) {
    minW = Math.max(0.5, best[2] - best[1]); minH = Math.max(0.5, best[4] - best[3]);
    maxIslands = best.length > 5 ? best[5] : 1;
    centerSolid = best.length > 6 ? best[6] : 1;
  }
  const o1Span = axis === "x" ? sz[1] : sz[0];
  const o2Span = axis === "z" ? sz[1] : sz[2];
  return {
    uPos,
    w: +minW.toFixed(1),
    h: +minH.toFixed(1),
    islands: maxIslands,
    centerSolid,
    o1Mid: 0.5 * (best[1] + best[2]) - 0.5 * o1Span,
    o2Mid: 0.5 * (best[3] + best[4]) - 0.5 * o2Span,
  };
}

function evaluateCut(idx) {
  const axis = document.getElementById("fx_axis").value || "x";
  const sz = currentPreview.size || [100, 30, 30];
  const span = axis === "x" ? sz[0] : (axis === "y" ? sz[1] : sz[2]);
  const gap = +document.getElementById("fx_gap").value || 1.2;
  const pinD = +document.getElementById("fx_pin").value || 4.0;
  const c = cuts[idx];
  const cs = sampleCrossSection(axis, c.pct);
  const minDim = Math.min(cs.w, cs.h);

  let minDistMm = 999;
  for (let j = 0; j < cuts.length; j++) {
    if (j === idx) continue;
    const d = Math.abs(cuts[j].pct - c.pct) * 0.01 * span;
    if (d < minDistMm) minDistMm = d;
  }

  let level = "ok", reason = "", badgeTag = "";
  if (axis === "z" && c.style === "split_only") {
    level = "bad"; badgeTag = tr("w_float");
    reason = tr("r_z_split");
  } else if (cs.islands >= 2 && cs.centerSolid === 0) {
    level = "bad"; badgeTag = tr("w_gap_float");
    reason = tr("r_gap_float", {n: cs.islands});
  } else if (cs.islands >= 2) {
    level = "bad"; badgeTag = cs.islands + " " + tr("w_islands");
    reason = tr("r_islands", {n: cs.islands});
  } else if (minDistMm < gap + 3.2) {
    level = "bad"; badgeTag = tr("w_close");
    reason = tr("r_close", {d: minDistMm.toFixed(1)});
  } else if (c.pct < 7 || c.pct > 93) {
    level = "bad"; badgeTag = tr("w_tip");
    reason = tr("r_tip", {p: c.pct.toFixed(0)});
  } else if (c.style !== "split_only" && minDim < 5.0) {
    level = "bad"; badgeTag = tr("w_thin_bad");
    reason = tr("r_thin_bad", {w: cs.w, h: cs.h, j: jointLabel(c.style)});
  } else if (c.style !== "split_only" && (minDim < Math.max(7.5, pinD * 1.85))) {
    level = "thin"; badgeTag = tr("w_thin");
    reason = tr("r_thin_ok", {w: cs.w, h: cs.h});
  }
  return { ...cs, level, reason, badgeTag };
}

function renderCutList() {
  const box = document.getElementById("cutList");
  const axis = document.getElementById("fx_axis").value || "x";
  const sz = currentPreview.size || [100, 30, 30];
  const span = axis === "x" ? sz[0] : (axis === "y" ? sz[1] : sz[2]);
  box.innerHTML = "";
  const badMsgs = [], thinMsgs = [];

  cuts.forEach((c, idx) => {
    const ev = evaluateCut(idx);
    if (ev.level === "bad") badMsgs.push(tr("cut_lbl") + " #" + (idx + 1) + " (" + c.pct.toFixed(0) + "%): " + ev.reason);
    else if (ev.level === "thin") thinMsgs.push(tr("cut_lbl") + " #" + (idx + 1) + " (" + c.pct.toFixed(0) + "%): " + ev.reason);

    const row = document.createElement("div");
    row.className = "cut-row" + (idx === selectedCut ? " sel" : "") + (ev.level === "bad" ? " bad" : (ev.level === "thin" ? " thin" : ""));
    row.innerHTML =
      '<span class="cut-idx">#' + (idx + 1) + '</span>' +
      '<select data-act="style" data-i="' + idx + '">' +
        '<option value="pin_slot"' + (c.style === "pin_slot" ? " selected" : "") + '>' + tr("j_pin_slot") + '</option>' +
        '<option value="chain_link"' + (c.style === "chain_link" ? " selected" : "") + '>' + tr("j_chain_link") + '</option>' +
        '<option value="ball_socket"' + (c.style === "ball_socket" ? " selected" : "") + '>' + tr("j_ball_socket") + '</option>' +
        '<option value="split_only"' + (c.style === "split_only" ? " selected" : "") + '>' + tr("j_split_only") + '</option>' +
      '</select>' +
      '<input type="number" data-act="pct" data-i="' + idx + '" min="6" max="94" step="1" value="' + c.pct.toFixed(0) + '" title="' + tr("tip_pct") + '">' +
      '<span class="q-pill ' + (ev.level === "ok" ? "q-ok" : (ev.level === "thin" ? "q-thin" : "q-bad")) + '">' +
        (ev.badgeTag || (ev.level === "ok" ? tr("leg_ok") + " " : tr("leg_risky") + " ")) + ev.w + '×' + ev.h +
      '</span>' +
      '<button class="cut-del" data-act="del" data-i="' + idx + '" title="' + tr("tip_del") + '">×</button>';

    row.addEventListener("click", e => {
      if (e.target.dataset.act === "del") {
        cuts.splice(idx, 1);
        if (selectedCut >= cuts.length) selectedCut = cuts.length - 1;
        renderCutList(); drawViewport();
        return;
      }
      selectedCut = idx;
      document.querySelectorAll(".cut-row").forEach((r, ri) => r.classList.toggle("sel", ri === idx));
      drawViewport();
    });
    row.querySelector('[data-act="style"]').addEventListener("change", e => {
      cuts[idx].style = e.target.value;
      renderCutList(); drawViewport();
    });
    row.querySelector('[data-act="pct"]').addEventListener("change", e => {
      cuts[idx].pct = Math.max(6, Math.min(94, +e.target.value || 50));
      cuts.sort((a, b) => a.pct - b.pct);
      renderCutList(); drawViewport();
    });
    box.appendChild(row);
  });

  const adv = document.getElementById("flexiAdvisor");
  if (badMsgs.length) {
    adv.className = "advisor show err";
    adv.textContent = tr("adv_alert") + badMsgs[0] + (badMsgs.length > 1 ? " (+" + (badMsgs.length - 1) + " " + tr("more_lbl") + ")" : "");
  } else if (thinMsgs.length) {
    adv.className = "advisor show warn";
    adv.textContent = tr("adv_adapt") + thinMsgs[0];
  } else if (cuts.length) {
    adv.className = "advisor show ok";
    adv.textContent = tr("adv_all_ok", {n: cuts.length, ax: axis.toUpperCase(), sp: span.toFixed(1)});
  } else {
    adv.className = "advisor";
  }
}

function updateBobbleAdvisor() {
  const pct = +document.getElementById("bb_pct").value || 54;
  const sdia = +document.getElementById("bb_sdia").value || 12;
  const cs = sampleCrossSection("z", pct);
  const neckW = Math.min(cs.w, cs.h);
  const maxSafe = Math.max(4.2, +(neckW * 0.72 - 0.56).toFixed(1));
  const adv = document.getElementById("bobbleAdvisor");
  if (neckW < 6.0) {
    adv.className = "advisor show err";
    adv.textContent = tr("bb_thin", {w: cs.w, h: cs.h, p: pct});
  } else if (sdia > maxSafe) {
    adv.className = "advisor show warn";
    adv.textContent = tr("bb_clamp", {nw: neckW.toFixed(1), p: pct, ms: maxSafe.toFixed(1)});
  } else {
    adv.className = "advisor show ok";
    adv.textContent = tr("bb_ok", {w: cs.w, h: cs.h, p: pct, sd: sdia.toFixed(1)});
  }
}

function syncCanvas() {
  const cv = document.getElementById("prevCanvas");
  const rect = cv.getBoundingClientRect();
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const W = Math.max(260, Math.round(rect.width || 460));
  const H = Math.max(240, Math.round(rect.height || 300));
  if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) {
    cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
  }
  const ctx = cv.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { ctx, W, H };
}

function project3D(x, y, z, scale, cx, cy) {
  const cyaw = Math.cos(camYaw), syaw = Math.sin(camYaw);
  const cp = Math.cos(camPitch), sp = Math.sin(camPitch);
  const x1 = x * cyaw - y * syaw;
  const y1 = x * syaw + y * cyaw;
  const z1 = z;
  const y2 = y1 * cp - z1 * sp;
  const z2 = y1 * sp + z1 * cp;
  return { sx: cx + x1 * scale, sy: cy - z2 * scale, depth: y2 };
}

function drawJointIcon(ctx, sx, sy, style, color, isSel) {
  ctx.save();
  ctx.translate(sx, sy);
  ctx.fillStyle = "#0b1120";
  ctx.strokeStyle = color;
  ctx.lineWidth = isSel ? 2.6 : 1.8;
  ctx.beginPath(); ctx.arc(0, 0, isSel ? 12 : 10, 0, Math.PI * 2); ctx.fill(); ctx.stroke();

  ctx.strokeStyle = "#f8fafc";
  ctx.fillStyle = color;
  ctx.lineWidth = 1.6;
  if (style === "pin_slot") {
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(-6, -3.5, 12, 7, 3);
    else ctx.rect(-6, -3.5, 12, 7);
    ctx.stroke();
    ctx.beginPath(); ctx.arc(0, 0, 2.5, 0, Math.PI * 2); ctx.fill();
  } else if (style === "chain_link") {
    ctx.beginPath(); ctx.ellipse(-3, 0, 4.2, 2.8, 0, 0, Math.PI * 2); ctx.stroke();
    ctx.beginPath(); ctx.ellipse(3, 0, 4.2, 2.8, 0, 0, Math.PI * 2); ctx.stroke();
  } else if (style === "ball_socket") {
    ctx.beginPath(); ctx.arc(0, 0, 5.5, -Math.PI * 0.65, Math.PI * 0.65); ctx.stroke();
    ctx.beginPath(); ctx.arc(0, 0, 2.8, 0, Math.PI * 2); ctx.fill();
  } else {
    ctx.setLineDash([2, 2]);
    ctx.beginPath(); ctx.moveTo(0, -6); ctx.lineTo(0, 6); ctx.stroke();
    ctx.setLineDash([]);
  }
  ctx.restore();
}

function drawViewport() {
  const { ctx, W, H } = syncCanvas();
  ctx.clearRect(0, 0, W, H);

  ctx.strokeStyle = "rgba(56,189,248,0.06)"; ctx.lineWidth = 1;
  for (let x = 0; x < W; x += 24) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke(); }
  for (let y = 0; y < H; y += 24) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); }

  const sz = currentPreview.size || [100, 30, 30];
  const m3 = currentPreview.mesh3d || { v: [], f: [] };
  const radius = Math.max(12, Math.hypot(sz[0], sz[1], sz[2]) * 0.54);
  const scale = Math.min(W, H) * 0.42 / radius;
  const cx = W * 0.5, cy = H * 0.52;

  const zFloor = -sz[2] * 0.5;
  const fx = Math.max(sz[0], 30) * 0.65, fy = Math.max(sz[1], 30) * 0.65;
  const fc = [
    project3D(-fx, -fy, zFloor, scale, cx, cy),
    project3D(fx, -fy, zFloor, scale, cx, cy),
    project3D(fx, fy, zFloor, scale, cx, cy),
    project3D(-fx, fy, zFloor, scale, cx, cy),
  ];
  ctx.beginPath();
  ctx.moveTo(fc[0].sx, fc[0].sy); ctx.lineTo(fc[1].sx, fc[1].sy);
  ctx.lineTo(fc[2].sx, fc[2].sy); ctx.lineTo(fc[3].sx, fc[3].sy); ctx.closePath();
  ctx.fillStyle = "rgba(30,41,59,0.35)"; ctx.strokeStyle = "rgba(56,189,248,0.18)"; ctx.lineWidth = 1;
  ctx.fill(); ctx.stroke();

  if (m3.v && m3.v.length && m3.f && m3.f.length) {
    const pv = new Array(m3.v.length);
    for (let i = 0; i < m3.v.length; i++) {
      const p = m3.v[i];
      pv[i] = project3D(p[0], p[1], p[2], scale, cx, cy);
    }
    const drawList = [];
    const lx = 0.45, ly = -0.55, lz = 0.70;
    for (let i = 0; i < m3.f.length; i++) {
      const f = m3.f[i];
      const a = m3.v[f[0]], b = m3.v[f[1]], c = m3.v[f[2]];
      const ux = b[0] - a[0], uy = b[1] - a[1], uz = b[2] - a[2];
      const vx = c[0] - a[0], vy = c[1] - a[1], vz = c[2] - a[2];
      const nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
      const nl = Math.hypot(nx, ny, nz) || 1;
      const lum = Math.max(0.18, Math.min(1.0, 0.34 + 0.66 * Math.abs((nx * lx + ny * ly + nz * lz) / nl)));
      const pa = pv[f[0]], pb = pv[f[1]], pc = pv[f[2]];
      const depth = (pa.depth + pb.depth + pc.depth) / 3;
      drawList.push({ pa, pb, pc, depth, lum });
    }
    drawList.sort((a, b) => b.depth - a.depth);
    const showWire = drawList.length <= 1200;
    for (let i = 0; i < drawList.length; i++) {
      const t = drawList[i];
      const r = Math.round(38 + t.lum * 72);
      const g = Math.round(112 + t.lum * 96);
      const b = Math.round(168 + t.lum * 82);
      ctx.beginPath();
      ctx.moveTo(t.pa.sx, t.pa.sy); ctx.lineTo(t.pb.sx, t.pb.sy); ctx.lineTo(t.pc.sx, t.pc.sy);
      ctx.closePath();
      ctx.fillStyle = "rgb(" + r + "," + g + "," + b + ")";
      ctx.fill();
      if (showWire) {
        ctx.strokeStyle = "rgba(15,23,42,0.18)";
        ctx.lineWidth = 0.5;
        ctx.stroke();
      }
    }
  }

  projectedHandles = [];
  if (activeTab === "flexi") {
    const axis = document.getElementById("fx_axis").value || "x";
    const hx = sz[0] * 0.56, hy = sz[1] * 0.56, hz = sz[2] * 0.56;
    const pStart = axis === "x" ? project3D(-sz[0] * 0.5, 0, 0, scale, cx, cy)
      : (axis === "y" ? project3D(0, -sz[1] * 0.5, 0, scale, cx, cy) : project3D(0, 0, -sz[2] * 0.5, scale, cx, cy));
    const pEnd = axis === "x" ? project3D(sz[0] * 0.5, 0, 0, scale, cx, cy)
      : (axis === "y" ? project3D(0, sz[1] * 0.5, 0, scale, cx, cy) : project3D(0, 0, sz[2] * 0.5, scale, cx, cy));

    cuts.forEach((c, idx) => {
      const ev = evaluateCut(idx);
      const col = ev.level === "ok" ? "#10b981" : (ev.level === "thin" ? "#f59e0b" : "#ef4444");
      const rgba = ev.level === "ok" ? "rgba(16,185,129,0.20)" : (ev.level === "thin" ? "rgba(245,158,11,0.24)" : "rgba(239,68,68,0.28)");
      const frac = c.pct / 100 - 0.5;
      let corners, center;
      if (axis === "x") {
        const x = frac * sz[0];
        corners = [project3D(x, -hy, -hz, scale, cx, cy), project3D(x, hy, -hz, scale, cx, cy), project3D(x, hy, hz, scale, cx, cy), project3D(x, -hy, hz, scale, cx, cy)];
        center = project3D(x, ev.o1Mid, ev.o2Mid, scale, cx, cy);
      } else if (axis === "y") {
        const y = frac * sz[1];
        corners = [project3D(-hx, y, -hz, scale, cx, cy), project3D(hx, y, -hz, scale, cx, cy), project3D(hx, y, hz, scale, cx, cy), project3D(-hx, y, hz, scale, cx, cy)];
        center = project3D(ev.o1Mid, y, ev.o2Mid, scale, cx, cy);
      } else {
        const z = frac * sz[2];
        corners = [project3D(-hx, -hy, z, scale, cx, cy), project3D(hx, -hy, z, scale, cx, cy), project3D(hx, hy, z, scale, cx, cy), project3D(-hx, hy, z, scale, cx, cy)];
        center = project3D(ev.o1Mid, ev.o2Mid, z, scale, cx, cy);
      }
      ctx.beginPath();
      ctx.moveTo(corners[0].sx, corners[0].sy); ctx.lineTo(corners[1].sx, corners[1].sy);
      ctx.lineTo(corners[2].sx, corners[2].sy); ctx.lineTo(corners[3].sx, corners[3].sy); ctx.closePath();
      ctx.fillStyle = rgba; ctx.strokeStyle = col; ctx.lineWidth = idx === selectedCut ? 2.4 : 1.4;
      ctx.fill(); ctx.stroke();

      drawJointIcon(ctx, center.sx, center.sy, c.style, col, idx === selectedCut);
      projectedHandles.push({ idx, sx: center.sx, sy: center.sy, u0x: pStart.sx, u0y: pStart.sy, u1x: pEnd.sx, u1y: pEnd.sy });
    });

    const axisLabel = axis === "z" ? tr("hud_ax_z") : (axis === "y" ? tr("hud_ax_y") : tr("hud_ax_x"));
    ctx.fillStyle = "rgba(226,232,240,0.88)"; ctx.font = "700 10.5px system-ui,sans-serif";
    ctx.fillText(axisLabel + " · " + cuts.length + " " + tr("hud_cuts"), 10, 16);
    document.getElementById("estText").textContent = tr("est_flexi", {c: cuts.length, s: cuts.length + 1, ax: axis.toUpperCase()});
  } else {
    const pct = +document.getElementById("bb_pct").value || 54;
    const tilt = (+document.getElementById("bb_tilt").value || 0) * Math.PI / 180;
    const z = (pct / 100 - 0.5) * sz[2];
    const hx = sz[0] * 0.62, hy = sz[1] * 0.62;
    const dz = Math.tan(tilt) * hx;
    const cs = sampleCrossSection("z", pct);
    const neckW = Math.min(cs.w, cs.h);
    const col = neckW < 6 ? "#ef4444" : (neckW * 0.72 < (+document.getElementById("bb_sdia").value || 12) ? "#f59e0b" : "#10b981");
    const corners = [
      project3D(-hx, -hy, z - dz, scale, cx, cy), project3D(hx, -hy, z + dz, scale, cx, cy),
      project3D(hx, hy, z + dz, scale, cx, cy), project3D(-hx, hy, z - dz, scale, cx, cy),
    ];
    ctx.beginPath();
    ctx.moveTo(corners[0].sx, corners[0].sy); ctx.lineTo(corners[1].sx, corners[1].sy);
    ctx.lineTo(corners[2].sx, corners[2].sy); ctx.lineTo(corners[3].sx, corners[3].sy); ctx.closePath();
    ctx.fillStyle = "rgba(245,158,11,0.22)"; ctx.strokeStyle = col; ctx.lineWidth = 2.2;
    ctx.fill(); ctx.stroke();

    const pBot = project3D(0, 0, -sz[2] * 0.5, scale, cx, cy);
    const pTop = project3D(0, 0, sz[2] * 0.5, scale, cx, cy);
    const pMid = project3D(0, 0, z, scale, cx, cy);
    projectedNeck = { sy: pMid.sy, z0y: pBot.sy, z1y: pTop.sy };

    ctx.fillStyle = "#fde68a"; ctx.font = "700 11px system-ui,sans-serif";
    ctx.fillText(tr("hud_neck") + " " + pct + "% (" + (sz[2] * pct / 100).toFixed(1) + " mm · W=" + neckW.toFixed(1) + "mm)", 10, 16);
    const sp = document.getElementById("bb_spr").value;
    document.getElementById("estText").textContent = tr("est_head") + " " + (+document.getElementById("bb_scale").value).toFixed(2) + "× · " + (sp === "compliant_s" ? tr("spr_s_short") : (sp === "helical_coil" ? tr("spr_h_short") : tr("spr_m_short")));
    updateBobbleAdvisor();
  }
  document.getElementById("prevDim").textContent = sz[0] + " × " + sz[1] + " × " + sz[2] + " mm";
}

function setCam(mode) {
  camMode = mode;
  document.querySelectorAll("[data-cam]").forEach(b => b.classList.toggle("active", b.dataset.cam === mode));
  if (mode === "iso") { camYaw = -0.52; camPitch = 0.34; }
  else if (mode === "front") { camYaw = 0; camPitch = 0; }
  else if (mode === "side") { camYaw = Math.PI * 0.5; camPitch = 0; }
  else if (mode === "top") { camYaw = 0; camPitch = Math.PI * 0.49; }
  drawViewport();
}

function setTab(tab) {
  activeTab = tab;
  document.querySelectorAll(".tab-btn").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".sec").forEach(s => s.classList.toggle("active", s.id === "sec-" + tab));
  drawViewport();
}

const pcv = document.getElementById("prevCanvas");
pcv.addEventListener("mousedown", e => {
  const r = pcv.getBoundingClientRect();
  const mx = e.clientX - r.left, my = e.clientY - r.top;
  lastMouse = { x: mx, y: my };
  if (activeTab === "flexi") {
    for (let i = 0; i < projectedHandles.length; i++) {
      const h = projectedHandles[i];
      if (Math.hypot(mx - h.sx, my - h.sy) <= 15) {
        draggingMode = "cut"; dragCutIdx = h.idx; selectedCut = h.idx;
        renderCutList(); drawViewport();
        return;
      }
    }
  } else if (Math.abs(my - projectedNeck.sy) <= 16) {
    draggingMode = "neck";
    return;
  }
  draggingMode = "orbit";
});

window.addEventListener("mouseup", () => {
  if (draggingMode === "cut") { cuts.sort((a, b) => a.pct - b.pct); renderCutList(); drawViewport(); }
  draggingMode = null; dragCutIdx = -1;
});

window.addEventListener("mousemove", e => {
  if (!draggingMode) return;
  const r = pcv.getBoundingClientRect();
  const mx = e.clientX - r.left, my = e.clientY - r.top;
  if (draggingMode === "orbit") {
    camYaw += (mx - lastMouse.x) * 0.012;
    camPitch = Math.max(-1.45, Math.min(1.45, camPitch + (my - lastMouse.y) * 0.012));
    camMode = "iso";
    document.querySelectorAll("[data-cam]").forEach(b => b.classList.toggle("active", b.dataset.cam === "iso"));
    lastMouse = { x: mx, y: my };
    drawViewport();
  } else if (draggingMode === "cut" && dragCutIdx >= 0 && dragCutIdx < cuts.length) {
    const h = projectedHandles.find(x => x.idx === dragCutIdx);
    if (h) {
      const vx = h.u1x - h.u0x, vy = h.u1y - h.u0y;
      const len2 = vx * vx + vy * vy;
      if (len2 > 25) {
        const t = ((mx - h.u0x) * vx + (my - h.u0y) * vy) / len2;
        cuts[dragCutIdx].pct = Math.max(6, Math.min(94, +(t * 100).toFixed(1)));
        renderCutList(); drawViewport();
      }
    }
  } else if (draggingMode === "neck") {
    const denom = projectedNeck.z1y - projectedNeck.z0y;
    if (Math.abs(denom) > 10) {
      const pct = Math.max(25, Math.min(80, Math.round(((my - projectedNeck.z0y) / denom) * 100)));
      document.getElementById("bb_pct").value = pct;
      document.getElementById("bb_pct_lbl").textContent = pct + "%";
      drawViewport();
    }
  }
});

document.querySelectorAll(".tab-btn").forEach(b => b.addEventListener("click", () => setTab(b.dataset.tab)));
document.querySelectorAll("[data-cam]").forEach(b => b.addEventListener("click", () => setCam(b.dataset.cam)));
document.getElementById("langSel").addEventListener("change", e => applyLang(e.target.value));
document.getElementById("bb_pct").addEventListener("input", e => { document.getElementById("bb_pct_lbl").textContent = e.target.value + "%"; drawViewport(); });
document.getElementById("fx_axis").addEventListener("change", () => {
  const ax = document.getElementById("fx_axis").value;
  if (ax === "z") setCam("front"); else if (ax === "y") setCam("side"); else setCam("iso");
  renderCutList(); drawViewport();
});
document.getElementById("fx_segs").addEventListener("change", () => distributeCuts(document.getElementById("fx_segs").value));
document.getElementById("btnDistribute").addEventListener("click", () => distributeCuts(document.getElementById("fx_segs").value));
document.getElementById("btnAddCut").addEventListener("click", () => {
  if (cuts.length >= 11) { setStatus(tr("msg_max_cuts"), "warn"); return; }
  const st = document.getElementById("fx_joint").value || "pin_slot";
  const pts = [0, ...cuts.map(c => c.pct).sort((a, b) => a - b), 100];
  let bestMid = 50, bestGap = 0;
  for (let i = 0; i < pts.length - 1; i++) {
    if (pts[i + 1] - pts[i] > bestGap) { bestGap = pts[i + 1] - pts[i]; bestMid = 0.5 * (pts[i] + pts[i + 1]); }
  }
  cuts.push({ pct: +Math.max(8, Math.min(92, bestMid)).toFixed(1), style: st });
  cuts.sort((a, b) => a.pct - b.pct);
  selectedCut = cuts.findIndex(c => Math.abs(c.pct - bestMid) < 0.2);
  renderCutList(); drawViewport();
});
document.getElementById("btnApplyAll").addEventListener("click", () => {
  const st = document.getElementById("fx_joint").value || "pin_slot";
  cuts.forEach(c => { c.style = st; });
  renderCutList(); drawViewport();
});
["fx_gap", "fx_clr", "fx_pin", "bb_tilt", "bb_scale", "bb_spr", "bb_sdia", "bb_sdep"].forEach(id => {
  const el = document.getElementById(id);
  if (el) { el.addEventListener("input", () => { renderCutList(); drawViewport(); }); el.addEventListener("change", () => { renderCutList(); drawViewport(); }); }
});

document.querySelectorAll("[data-recipe]").forEach(btn => btn.addEventListener("click", () => {
  const r = btn.dataset.recipe;
  if (r === "flexi_slug") {
    setTab("flexi"); document.getElementById("starterSel").value = "flexi_slug";
    document.getElementById("fx_axis").value = "x"; document.getElementById("fx_segs").value = 6;
    document.getElementById("fx_joint").value = "pin_slot";
    distributeCuts(6, "pin_slot"); setCam("iso");
    post({ action: "load_starter", preset: "flexi_slug" });
  } else if (r === "flexi_dino") {
    setTab("flexi"); document.getElementById("starterSel").value = "flexi_dino";
    document.getElementById("fx_axis").value = "x"; document.getElementById("fx_segs").value = 5;
    cuts = [{ pct: 18, style: "pin_slot" }, { pct: 40, style: "pin_slot" }, { pct: 62, style: "chain_link" }, { pct: 78, style: "ball_socket" }];
    selectedCut = 0; setCam("iso");
    post({ action: "load_starter", preset: "flexi_dino" });
  } else if (r === "flexi_vertical") {
    setTab("flexi"); document.getElementById("starterSel").value = "bobble_chibi";
    document.getElementById("fx_axis").value = "z"; document.getElementById("fx_segs").value = 4;
    cuts = [{ pct: 28, style: "pin_slot" }, { pct: 52, style: "ball_socket" }, { pct: 74, style: "pin_slot" }];
    selectedCut = 1; setCam("front");
    post({ action: "load_starter", preset: "bobble_chibi" });
  } else if (r === "bobble_chibi") {
    setTab("bobblehead"); document.getElementById("starterSel").value = "bobble_chibi";
    document.getElementById("bb_pct").value = 56; document.getElementById("bb_pct_lbl").textContent = "56%";
    document.getElementById("bb_scale").value = 1.25; document.getElementById("bb_spr").value = "compliant_s";
    setCam("iso"); post({ action: "load_starter", preset: "bobble_chibi" });
  } else if (r === "bobble_bust") {
    setTab("bobblehead"); document.getElementById("starterSel").value = "bobble_bust";
    document.getElementById("bb_pct").value = 48; document.getElementById("bb_pct_lbl").textContent = "48%";
    document.getElementById("bb_scale").value = 1.15; document.getElementById("bb_spr").value = "helical_coil";
    setCam("iso"); post({ action: "load_starter", preset: "bobble_bust" });
  }
}));

document.getElementById("btnLoadStarter").addEventListener("click", () => {
  post({ action: "load_starter", preset: document.getElementById("starterSel").value });
});

const dz = document.getElementById("dropzone"), fi = document.getElementById("fileInp");
dz.addEventListener("click", () => fi.click());
dz.addEventListener("dragover", e => { e.preventDefault(); dz.classList.add("drag"); });
dz.addEventListener("dragleave", () => dz.classList.remove("drag"));
dz.addEventListener("drop", e => { e.preventDefault(); dz.classList.remove("drag"); if (e.dataTransfer.files[0]) handleFile(e.dataTransfer.files[0]); });
fi.addEventListener("change", () => { if (fi.files[0]) handleFile(fi.files[0]); });

function handleFile(file) {
  setStatus(tr("msg_reading", {f: file.name}), "");
  const reader = new FileReader();
  reader.onload = () => {
    const bytes = new Uint8Array(reader.result);
    let bin = "";
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    post({ action: "upload_mesh", filename: file.name, b64: btoa(bin) });
  };
  reader.readAsArrayBuffer(file);
}

const LS_KEY = "sevenlabs3d_flexi_bobble_preset_v2";
document.getElementById("btnSavePreset").addEventListener("click", () => {
  try {
    const data = { activeTab, cuts };
    document.querySelectorAll("input[id],select[id]").forEach(el => { if (el.id !== "fileInp") data[el.id] = el.value; });
    localStorage.setItem(LS_KEY, JSON.stringify(data));
    setStatus(tr("msg_saved"), "ok");
  } catch (e) { setStatus(tr("msg_save_unavail"), "warn"); }
});
document.getElementById("btnLoadPreset").addEventListener("click", () => {
  try {
    const raw = localStorage.getItem(LS_KEY);
    if (!raw) { setStatus(tr("msg_no_preset"), "warn"); return; }
    const data = JSON.parse(raw);
    Object.keys(data).forEach(k => { const el = document.getElementById(k); if (el && el.id !== "fileInp") el.value = data[k]; });
    if (Array.isArray(data.cuts)) cuts = data.cuts;
    document.getElementById("bb_pct_lbl").textContent = document.getElementById("bb_pct").value + "%";
    if (data.activeTab) setTab(data.activeTab);
    renderCutList(); drawViewport();
    setStatus(tr("msg_restored"), "ok");
  } catch (e) { setStatus(tr("msg_load_err"), "err"); }
});

function triggerGenerate(fmt) {
  setStatus(tr("msg_running", {fmt: fmt.toUpperCase()}), "");
  document.getElementById("btnGen3mf").disabled = true;
  if (activeTab === "flexi") {
    post({
      action: "generate", mode: "flexi", format: fmt,
      axis: document.getElementById("fx_axis").value,
      segments: cuts.length + 1,
      custom_cuts: cuts,
      joint_style: document.getElementById("fx_joint").value,
      cut_gap_mm: +document.getElementById("fx_gap").value,
      clearance_mm: +document.getElementById("fx_clr").value,
      pin_dia_mm: +document.getElementById("fx_pin").value,
      flat_bottom_trim_mm: +document.getElementById("fx_trim").value,
    });
  } else {
    post({
      action: "generate", mode: "bobblehead", format: fmt,
      neck_cut_pct: +document.getElementById("bb_pct").value,
      tilt_deg: +document.getElementById("bb_tilt").value,
      head_scale: +document.getElementById("bb_scale").value,
      spring_type: document.getElementById("bb_spr").value,
      socket_dia_mm: +document.getElementById("bb_sdia").value,
      socket_depth_mm: +document.getElementById("bb_sdep").value,
      clearance_mm: +document.getElementById("bb_clr").value,
    });
  }
}
document.getElementById("btnGen3mf").addEventListener("click", () => triggerGenerate("3mf"));
document.getElementById("btnGenStl").addEventListener("click", () => triggerGenerate("stl"));

function onBackendMessage(raw) {
  let d = raw;
  try { if (typeof raw === "string") d = JSON.parse(raw); } catch (e) { return; }
  if (!d || typeof d !== "object") return;
  document.getElementById("btnGen3mf").disabled = false;
  if (d.type === "mesh_loaded") {
    if (!d.ok) { setStatus(d.error || tr("msg_load_fail"), "err"); return; }
    currentPreview = d.preview || currentPreview;
    document.getElementById("meshBadge").textContent = d.label || tr("lbl_custom_mesh");
    document.getElementById("meshStats").textContent = (d.label || "Mesh") + " · " + d.info.triangles.toLocaleString() + " " + tr("lbl_tris") + " · " + d.info.open_edges + " " + tr("lbl_open_edges");
    const wb = document.getElementById("warnBox");
    if (d.info.warnings && d.info.warnings.length) { wb.style.display = "flex"; wb.textContent = d.info.warnings.join(" | "); }
    else { wb.style.display = "none"; }
    const sz = currentPreview.size || [100, 30, 30];
    if (d.auto_suggest_axis && activeTab === "flexi" && sz[2] > Math.max(sz[0], sz[1]) * 1.35) {
      document.getElementById("fx_axis").value = "z";
      setCam("front");
    }
    renderCutList(); drawViewport();
    setStatus(tr("msg_loaded", {l: d.label, t: d.info.triangles.toLocaleString()}), "ok");
  } else if (d.type === "result") {
    if (!d.ok) { setStatus(d.message || tr("msg_gen_fail"), "err"); return; }
    setStatus(d.message, (d.meta && d.meta.cut_warnings && d.meta.cut_warnings.length) ? "warn" : "ok");
    if (d.b64_data) {
      const bin = atob(d.b64_data);
      const arr = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([arr], { type: d.mime || "application/octet-stream" }));
      a.download = d.filename || "orca_flexi_bobblehead.3mf";
      document.body.appendChild(a); a.click(); a.remove();
    }
  }
}

window.addEventListener("message", e => onBackendMessage(e.data));
if (window.orca && typeof window.orca.onMessage === "function") window.orca.onMessage(onBackendMessage);
window.addEventListener("resize", drawViewport);
if (typeof ResizeObserver !== "undefined") new ResizeObserver(() => drawViewport()).observe(pcv);

(function initTheme() {
  const mq = window.matchMedia ? window.matchMedia("(prefers-color-scheme: light)") : null;
  const saved = (() => { try { return localStorage.getItem("orca_flexi_theme"); } catch(e) { return null; } })();
  function applyTheme(t) {
    document.documentElement.setAttribute("data-theme", t);
    const btn = document.getElementById("btnTheme");
    if (btn) btn.textContent = (t === "light") ? "🌙" : "☀️";
  }
  applyTheme(saved || (mq && mq.matches ? "light" : "dark"));
  if (mq && mq.addEventListener) {
    mq.addEventListener("change", e => {
      let s = null;
      try { s = localStorage.getItem("orca_flexi_theme"); } catch(_) {}
      if (!s) applyTheme(e.matches ? "light" : "dark");
    });
  }
  const btn = document.getElementById("btnTheme");
  if (btn) btn.addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "light" ? "dark" : "light";
    try { localStorage.setItem("orca_flexi_theme", next); } catch(_) {}
    applyTheme(next);
  });
})();
if (INIT_STATE.default_clearance) {
  const clrEl = document.getElementById("fx_clr");
  if (clrEl) clrEl.value = Number(INIT_STATE.default_clearance).toFixed(2);
}
document.getElementById("langSel").value = INIT_STATE.ui_language || "en";
applyLang(INIT_STATE.ui_language || "en");
distributeCuts(6, "pin_slot");
</script>
</body>
</html>
"""

CONFIG_UI_HTML = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Orca Flexi &amp; Bobblehead Studio Settings</title>
<style>
*{box-sizing:border-box;margin:0;padding:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
html,body{background:#0b1120;color:#f1f5f9;padding:10px;font-size:12.5px;color-scheme:dark}
.card{max-width:720px;margin:0 auto;background:#111827;border:1px solid #1f2937;border-radius:10px;padding:14px}
h1{font-size:14.5px;color:#38bdf8;margin-bottom:4px}
.sub{font-size:11.5px;color:#94a3b8;margin-bottom:10px}
.g2{display:grid;grid-template-columns:1fr 1fr;gap:10px}
label{display:block;font-size:11px;font-weight:600;color:#cbd5e1;margin-bottom:4px}
select,input{width:100%;padding:6px 8px;border-radius:6px;border:1px solid #334155;background:#0f172a;color:#f1f5f9;font-size:12px}
.note{margin-top:10px;font-size:11px;color:#94a3b8;background:#0f172a;border:1px solid #1e293b;border-radius:7px;padding:8px}

@media (prefers-color-scheme: light) {
  html, body { background: #f1f5f9 !important; color: #0f172a !important; color-scheme: light; }
  .card { background: #ffffff !important; border-color: #cbd5e1 !important; color: #0f172a !important; }
  h1 { color: #0369a1 !important; }
  .sub, label { color: #475569 !important; }
  input, select { background: #ffffff !important; color: #0f172a !important; border-color: #cbd5e1 !important; color-scheme: light; }
  .note { background: #f8fafc !important; border-color: #cbd5e1 !important; color: #475569 !important; }
}

</style></head>
<body>
<div class="card">
  <h1>Orca Flexi &amp; Bobblehead Studio v__PLUGIN_VERSION__</h1>
  <div class="sub">100% Offline 3D CSG Studio by @sevenlabs3d</div>
  <div class="g2">
    <div>
      <label>Interface Language</label>
      <select id="cfg_lang">
        <option value="en">English</option><option value="pt">Português</option><option value="es">Español</option>
        <option value="de">Deutsch</option><option value="fr">Français</option><option value="zh">中文</option><option value="ja">日本語</option>
      </select>
    </div>
    <div>
      <label>Default PIP Clearance (mm)</label>
      <input type="number" id="cfg_clr" min="0.20" max="0.60" step="0.02" value="0.35">
    </div>
  </div>
  <div class="note">Powered 100% offline by <b>manifold3d</b> &amp; <b>numpy</b> inside OrcaSlicer 2.5+.</div>
</div>
<script>
const INIT_CFG = __INIT_CFG__;
if (INIT_CFG.ui_language) document.getElementById("cfg_lang").value = INIT_CFG.ui_language;
if (INIT_CFG.default_clearance) document.getElementById("cfg_clr").value = INIT_CFG.default_clearance;
function saveCfg() {
  if (window.orca && typeof window.orca.postMessage === "function") {
    window.orca.postMessage(JSON.stringify({
      action: "save_config",
      ui_language: document.getElementById("cfg_lang").value,
      default_clearance: parseFloat(document.getElementById("cfg_clr").value) || 0.35,
    }));
  }
}
document.getElementById("cfg_lang").addEventListener("change", saveCfg);
document.getElementById("cfg_clr").addEventListener("change", saveCfg);
</script>
</body></html>"""


# =============================================================================
# 6. Controller, OrcaSlicer 2.5+ Capabilities & Self-Test
# =============================================================================
_DEFAULT_CFG: Dict[str, Any] = {"ui_language": "", "default_clearance": 0.35}
_SUPPORTED_LANGS = ("en", "pt", "es", "de", "fr", "zh", "ja")


def _detect_ui_language() -> str:
    explicit = str(_DEFAULT_CFG.get("ui_language") or "").strip().lower()[:2]
    if explicit in _SUPPORTED_LANGS:
        return explicit
    if orca:
        try:
            raw_lang = ""
            if hasattr(orca, "host") and hasattr(orca.host, "app_language"):
                raw_lang = str(orca.host.app_language() or "")
            elif hasattr(orca, "get_language"):
                raw_lang = str(orca.get_language() or "")
            code = raw_lang.strip().lower()[:2]
            if code in _SUPPORTED_LANGS:
                return code
        except Exception:
            pass
    return "en"


class FlexiBobbleheadController:
    _dock_handle: Any = None
    _current_mesh: Optional[MeshData] = None
    _current_label: str = "Flexi Slug Starter"

    @classmethod
    def _ensure_mesh(cls) -> MeshData:
        if cls._current_mesh is None or cls._current_mesh.is_empty():
            cls._current_mesh = Primitives.build_starter_mesh("flexi_slug")
            cls._current_label = "Flexi Slug Starter"
        return cls._current_mesh

    @classmethod
    def render_html(cls) -> str:
        mesh = cls._ensure_mesh()
        state = {
            "ui_language": _detect_ui_language(),
            "default_clearance": float(_DEFAULT_CFG.get("default_clearance", 0.35)),
            "preview": mesh.preview_3d_bundle(),
        }
        return (
            MAIN_UI_HTML
            .replace("__PLUGIN_VERSION__", PLUGIN_VERSION)
            .replace("__INIT_STATE_JSON__", json.dumps(state))
        )

    @classmethod
    def render_config_ui(cls) -> str:
        cfg_eff = dict(_DEFAULT_CFG)
        cfg_eff["ui_language"] = _detect_ui_language()
        return (
            CONFIG_UI_HTML
            .replace("__PLUGIN_VERSION__", PLUGIN_VERSION)
            .replace("__INIT_CFG__", json.dumps(cfg_eff))
        )

    @classmethod
    def handle_message(cls, d: Dict[str, Any], post_fn: Any) -> None:
        action = str(d.get("action", ""))
        try:
            if action == "save_config":
                for k in _DEFAULT_CFG:
                    if k in d:
                        _DEFAULT_CFG[k] = d[k]
                return

            if action == "load_starter":
                preset = str(d.get("preset", "flexi_slug"))
                mesh = Primitives.build_starter_mesh(preset)
                cls._current_mesh = mesh
                cls._current_label = preset.replace("_", " ").title()
                sx, sy, sz = mesh.size()
                post_fn(json.dumps({
                    "type": "mesh_loaded", "ok": True, "label": cls._current_label,
                    "preview": mesh.preview_3d_bundle(),
                    "info": {"triangles": len(mesh.tris), "open_edges": mesh.count_open_edges(), "size": [round(sx, 1), round(sy, 1), round(sz, 1)], "warnings": []},
                }))
                return

            if action == "upload_mesh":
                raw = base64.b64decode(str(d.get("b64", "")))
                fname = str(d.get("filename", "model.stl"))
                mesh, info = MeshIO.load_any_bytes(raw, fname)
                cls._current_mesh = mesh
                cls._current_label = fname
                post_fn(json.dumps({
                    "type": "mesh_loaded", "ok": True, "label": fname,
                    "preview": mesh.preview_3d_bundle(), "info": info,
                }))
                return

            if action == "generate":
                t0 = time.perf_counter()
                mesh = cls._ensure_mesh()
                mode = str(d.get("mode", "flexi"))
                fmt = str(d.get("format", "3mf")).lower()
                if mode == "bobblehead":
                    parts, meta = FlexiBobbleheadEngine.build_bobblehead(
                        mesh,
                        neck_cut_pct=float(d.get("neck_cut_pct", 54.0)),
                        tilt_deg=float(d.get("tilt_deg", 0.0)),
                        head_scale=float(d.get("head_scale", 1.20)),
                        spring_type=str(d.get("spring_type", "compliant_s")),
                        socket_dia_mm=float(d.get("socket_dia_mm", 12.0)),
                        socket_depth_mm=float(d.get("socket_depth_mm", 12.0)),
                        clearance_mm=float(d.get("clearance_mm", 0.28)),
                    )
                    base_fn = f"orca_bobblehead_{meta['spring_type']}"
                else:
                    parts, meta = FlexiBobbleheadEngine.build_auto_flexi(
                        mesh,
                        axis=str(d.get("axis", "x")),
                        segments=int(d.get("segments", 6)),
                        cut_gap_mm=float(d.get("cut_gap_mm", 1.2)),
                        clearance_mm=float(d.get("clearance_mm", 0.35)),
                        pin_dia_mm=float(d.get("pin_dia_mm", 4.0)),
                        joint_style=str(d.get("joint_style", "pin_slot")),
                        flat_bottom_trim_mm=float(d.get("flat_bottom_trim_mm", 0.4)),
                        custom_cuts=d.get("custom_cuts"),
                    )
                    base_fn = f"orca_flexi_{meta['segments']}segs"

                fname = f"{base_fn}.{fmt}"
                if fmt == "stl":
                    merged = MeshData.merge([m.translate(ox, oy, oz) for _, m, (ox, oy, oz) in parts])
                    raw_out = MeshIO.export_binary_stl(merged)
                    mime = "application/octet-stream"
                else:
                    raw_out = MeshIO.export_3mf(parts, title=base_fn, as_assembly=(mode == "flexi"))
                    mime = "application/vnd.ms-package.3dmanufacturing-3dmodel+xml"

                ms = round((time.perf_counter() - t0) * 1000.0, 1)
                warn_list = meta.get("cut_warnings") or []
                msg = f"{fname} ready ({len(parts)} parts · {meta['triangles']:,} tris · {meta['open_edges']} open edges · {meta['engine']} · {ms} ms)"
                if warn_list:
                    msg += " | WARNING: " + " ; ".join(warn_list[:2])
                resp: Dict[str, Any] = {"type": "result", "ok": True, "filename": fname, "mime": mime, "message": msg, "meta": meta}
                if len(raw_out) <= 12 * 1024 * 1024:
                    resp["b64_data"] = base64.b64encode(raw_out).decode("ascii")
                post_fn(json.dumps(resp))
        except Exception as exc:
            post_fn(json.dumps({"type": "result", "ok": False, "message": f"Error: {exc}"}))

    @classmethod
    def open_or_show_dock(cls) -> Any:
        if not orca:
            return None
        try:
            if cls._dock_handle and hasattr(cls._dock_handle, "is_open") and cls._dock_handle.is_open():
                cls._dock_handle.show()
                return cls._dock_handle
        except Exception:
            cls._dock_handle = None
        try:
            def _on_msg(msg: Any) -> None:
                d = json.loads(msg) if isinstance(msg, str) else dict(msg or {})
                post_fn = (lambda m: cls._dock_handle.post(m)) if cls._dock_handle else (lambda _m: None)
                cls.handle_message(d, post_fn)
            cls._dock_handle = orca.host.ui.create_dock_panel(
                html=cls.render_html(), title=PLUGIN_NAME, width=540, height=680, on_message=_on_msg, dock="right",
            )
            return cls._dock_handle
        except Exception:
            return None

    @classmethod
    def close_dock(cls) -> None:
        if cls._dock_handle and hasattr(cls._dock_handle, "close"):
            try:
                cls._dock_handle.close()
            except Exception:
                pass
        cls._dock_handle = None


_PagesBase = getattr(getattr(orca, "pages", None), "PagesPluginCapabilityBase", object) if orca else object
_ScriptBase = getattr(getattr(orca, "script", None), "ScriptPluginCapabilityBase", object) if orca else object
_PluginBase = getattr(orca, "base", object) if orca else object


class OrcaFlexiBobblePageCapability(_PagesBase):
    def get_name(self) -> str: return "Flexi & Bobblehead"
    def has_config_ui(self) -> bool: return True
    def get_default_config(self) -> Dict[str, Any]: return dict(_DEFAULT_CFG)
    def get_config_ui(self) -> str: return FlexiBobbleheadController.render_config_ui()
    def get_ui(self) -> str: return FlexiBobbleheadController.render_html()
    def get_html(self) -> str: return self.get_ui()
    def on_message(self, raw: Any) -> None:
        d = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
        post_fn = (lambda m: self.post_message(m)) if hasattr(self, "post_message") else (lambda _m: None)
        FlexiBobbleheadController.handle_message(d, post_fn)


class OrcaFlexiBobbleScriptCapability(_ScriptBase):
    def get_name(self) -> str: return PLUGIN_NAME
    def has_config_ui(self) -> bool: return True
    def get_default_config(self) -> Dict[str, Any]: return dict(_DEFAULT_CFG)
    def get_config_ui(self) -> str: return FlexiBobbleheadController.render_config_ui()
    def on_unload(self) -> None: FlexiBobbleheadController.close_dock()
    def execute(self) -> Any:
        if not orca:
            _run_self_test()
            return None
        FlexiBobbleheadController.open_or_show_dock()
        return orca.ExecutionResult.success(f"{PLUGIN_NAME} v{PLUGIN_VERSION} ready.")


if orca and hasattr(orca, "plugin"):
    @orca.plugin
    class OrcaFlexiBobbleheadPlugin(_PluginBase):
        def register_capabilities(self) -> None:
            orca.register_capability(OrcaFlexiBobbleScriptCapability)
            orca.register_capability(OrcaFlexiBobblePageCapability)


def _run_self_test() -> None:
    t0 = time.perf_counter()
    print(f"=== Validation: {PLUGIN_NAME} v{PLUGIN_VERSION} (by {PLUGIN_AUTHOR}) ===")
    # 1. Starter meshes + STL/3MF round-trip I/O
    for st in ("flexi_slug", "flexi_dino", "bobble_chibi", "bobble_bust"):
        m = Primitives.build_starter_mesh(st)
        oe = m.count_open_edges()
        assert len(m.tris) > 50 and oe == 0, f"Starter {st} failed: oe={oe}"
        stl_b = MeshIO.export_binary_stl(m)
        m2, info = MeshIO.load_any_bytes(stl_b, f"{st}.stl")
        assert info["open_edges"] == 0 and len(m2.tris) == len(m.tris)
        print(f"  [PASS] Starter & STL I/O {st:14s} | {len(m.tris):4d} tris | {oe} open | size={info['size']}")

    # 2. Auto-Flexi Slicer (Pin-Slot + Chain-Link)
    slug = Primitives.build_starter_mesh("flexi_slug")
    parts_fx, meta_fx = FlexiBobbleheadEngine.build_auto_flexi(slug, "x", 6, 1.2, 0.35, 4.0, "pin_slot", 0.4)
    raw_fx = MeshIO.export_3mf(parts_fx, "flexi_slug_6")
    assert len(parts_fx) == 6 and meta_fx["open_edges"] == 0 and len(raw_fx) > 2000
    print(f"  [PASS] Auto-Flexi Pin-Slot 6x       | {meta_fx['triangles']:4d} tris | {meta_fx['open_edges']} open | 3MF={len(raw_fx):,} B")

    dino = Primitives.build_starter_mesh("flexi_dino")
    parts_fx2, meta_fx2 = FlexiBobbleheadEngine.build_auto_flexi(dino, "x", 5, 1.2, 0.35, 4.0, "chain_link", 0.4)
    raw_fx2 = MeshIO.export_3mf(parts_fx2, "flexi_dino_5")
    assert len(parts_fx2) == 5 and meta_fx2["open_edges"] == 0 and len(raw_fx2) > 2000
    print(f"  [PASS] Auto-Flexi Chain-Link 5x     | {meta_fx2['triangles']:4d} tris | {meta_fx2['open_edges']} open | 3MF={len(raw_fx2):,} B")

    # 3. STL -> Bobblehead (All 3 Spring Modes + 3MF round-trip)
    chibi = Primitives.build_starter_mesh("bobble_chibi")
    for spr_mode, exp_parts in (("compliant_s", 3), ("helical_coil", 3), ("metal_socket", 2)):
        parts_bb, meta_bb = FlexiBobbleheadEngine.build_bobblehead(chibi, 54.0, 0.0, 1.20, spr_mode, 12.0, 12.0, 0.28)
        raw_bb = MeshIO.export_3mf(parts_bb, f"bobble_{spr_mode}")
        assert len(parts_bb) == exp_parts and meta_bb["open_edges"] == 0 and len(raw_bb) > 2000
        # Verify 3MF reader round-trip
        m_rt, info_rt = MeshIO.load_any_bytes(raw_bb, "test.3mf")
        assert len(m_rt.tris) > 100
        print(f"  [PASS] Bobblehead ({spr_mode:12s})  | {meta_bb['triangles']:4d} tris | {meta_bb['open_edges']} open | 3MF={len(raw_bb):,} B")

    h1 = FlexiBobbleheadController.render_html()
    h2 = FlexiBobbleheadController.render_config_ui()
    assert "__PLUGIN_VERSION__" not in h1 and "__PLUGIN_VERSION__" not in h2
    # 4. Vertical Z-Axis Standing Flexi with Mixed Per-Cut Joint Styles (Pin-Slot + Ball-Socket + Split)
    parts_z, meta_z = FlexiBobbleheadEngine.build_auto_flexi(
        chibi, axis="z",
        custom_cuts=[
            {"pct": 28.0, "style": "pin_slot"},
            {"pct": 52.0, "style": "ball_socket"},
            {"pct": 76.0, "style": "split_only"},
        ],
    )
    assert meta_z["segments"] == 4 and meta_z["open_edges"] == 0 and meta_z["axis"] == "z"
    raw_z = MeshIO.export_3mf(parts_z, "flexi_vertical_z_4", as_assembly=True)
    assert len(raw_z) > 2000
    print(f"  [PASS] Vertical Z-Flexi Mixed 4x    | {meta_z['triangles']:4d} tris | {meta_z['open_edges']} open | 3MF={len(raw_z):,} B")

    # 5. Real 3D Preview Bundle (mesh3d + X/Y/Z cross-section profiles)
    pv = dino.preview_3d_bundle()
    assert len(pv["mesh3d"]["v"]) > 100 and len(pv["mesh3d"]["f"]) > 100
    assert len(pv["profiles"]["x"]) > 10 and len(pv["profiles"]["y"]) > 10 and len(pv["profiles"]["z"]) > 10
    print(f"  [PASS] 3D Preview Bundle + X/Y/Z    | {len(pv['mesh3d']['f']):4d} faces | prof=({len(pv['profiles']['x'])},{len(pv['profiles']['y'])},{len(pv['profiles']['z'])})")

    # 6. Multi-Island & Floating-Piece Detector (2 separate legs -> n_islands == 2 & center_solid == 0)
    two_legs = MeshData.merge([
        Primitives.box(-14.0, -5.0, 0.0, -6.0, 5.0, 30.0),
        Primitives.box(6.0, -5.0, 0.0, 14.0, 5.0, 30.0),
    ])
    pv_legs = two_legs.preview_3d_bundle()
    mid_bin = pv_legs["profiles"]["z"][len(pv_legs["profiles"]["z"]) // 2]
    assert mid_bin[5] == 2 and mid_bin[6] == 0 and two_legs.count_shells() == 2
    print(f"  [PASS] Floating/Island Detector     | islands={mid_bin[5]} | center_solid={mid_bin[6]} | shells={two_legs.count_shells()}")

    print(f"=== ALL 12 FLEXI & BOBBLEHEAD SELF-TESTS PASSED in {(time.perf_counter() - t0) * 1000:.1f} ms ===")


if __name__ == "__main__":
    _run_self_test()