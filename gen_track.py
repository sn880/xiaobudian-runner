# -*- coding: utf-8 -*-
"""
gen_track.py —— 在围栏内生成"真实 400m 田径场形状"的路线（直道 + 半圆）。

原理
  围栏来自 App 本地 mmkv 的 sp_geo_fence（四边形）。按围栏长轴方向摆一个
  标准跑道：两段直道 + 两个半圆，按弧长等距重采样（默认 1.2m），全程落在
  围栏内。配速沿起收减速 + 轻微起伏，硬约束在 3'30"~10'00"/km。

用法
  python gen_track.py --dist 2750 --pace 366 --lane 1.2
  python gen_track.py --dist 3000 --pace 360 --step 1.2 --out out/route_track.json
"""
from __future__ import annotations

import argparse
import json
import math
import os

import xbd_config

M_LAT = 111320.0


def m_per_lng(lat: float) -> float:
    return M_LAT * math.cos(math.radians(lat))


def fence_frame(poly):
    """返回 (中心, 长轴单位向量(E,N), 短轴单位向量(E,N), 长边, 短边)。"""
    lat0 = sum(p[0] for p in poly) / len(poly)
    lng0 = sum(p[1] for p in poly) / len(poly)
    kx = m_per_lng(lat0)
    P = [((p[1] - lng0) * kx, (p[0] - lat0) * M_LAT) for p in poly]

    def seg(i):
        a, b = P[i], P[(i + 1) % len(P)]
        return (b[0] - a[0], b[1] - a[1]), math.hypot(b[0] - a[0], b[1] - a[1])

    (d0, l0), (d1, l1) = seg(0), seg(1)
    if l0 >= l1:
        longd, longl, shortl = d0, l0, l1
    else:
        longd, longl, shortl = d1, l1, l0
    ln = math.hypot(*longd)
    u = (longd[0] / ln, longd[1] / ln)
    v = (-u[1], u[0])
    return (lat0, lng0), u, v, longl, shortl


def track_point(s, S, R, u, v):
    """给定弧长 s，返回局部坐标 (E,N)；跑道 = 直道 + 半圆 + 直道 + 半圆。"""
    L = 2 * S + 2 * math.pi * R
    s = s % L
    if s < S:                                    # 直道 1（沿 +u，偏 -v）
        t = s - S / 2
        return (u[0] * t - v[0] * R, u[1] * t - v[1] * R)
    s -= S
    if s < math.pi * R:                          # 半圆 1（+u 端）
        a = s / R
        cx, cy = u[0] * (S / 2), u[1] * (S / 2)
        return (cx + (-v[0] * math.cos(a) + u[0] * math.sin(a)) * R,
                cy + (-v[1] * math.cos(a) + u[1] * math.sin(a)) * R)
    s -= math.pi * R
    if s < S:                                    # 直道 2（沿 -u，偏 +v）
        t = S / 2 - s
        return (u[0] * t + v[0] * R, u[1] * t + v[1] * R)
    s -= S
    a = s / R                                    # 半圆 2（-u 端）
    cx, cy = -u[0] * (S / 2), -u[1] * (S / 2)
    return (cx + (v[0] * math.cos(a) - u[0] * math.sin(a)) * R,
            cy + (v[1] * math.cos(a) - u[1] * math.sin(a)) * R)


def inside(pt, poly) -> bool:
    """射线法判断 (lat,lng) 是否在多边形内。"""
    x, y = pt[1], pt[0]
    ins = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i][1], poly[i][0]
        x2, y2 = poly[(i + 1) % n][1], poly[(i + 1) % n][0]
        if (y1 > y) != (y2 > y):
            if x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                ins = not ins
    return ins


def build(dist_target, pace, step=1.2, lane=1.2, wobble=0.3,
          S=85.0, R=33.0, poly=None, verbose=True):
    """生成路线，返回 (points, center)。points 每项 {lat,lng,distance,t}。"""
    poly = poly or xbd_config.fence_polygon(xbd_config.load())
    (lat0, lng0), u, v, longl, shortl = fence_frame(poly)
    kx = m_per_lng(lat0)
    R += lane
    L = 2 * S + 2 * math.pi * R

    if verbose:
        print("围栏: 长边 %.0fm 短边 %.0fm  中心 %.6f,%.6f" % (longl, shortl, lat0, lng0))
        print("跑道: 直道 %.0fm 半径 %.1fm 单圈 %.1fm  需 %.2f 圈" %
              (S, R, L, dist_target / L))
        print("占位: 长 %.0fm 宽 %.0fm  (围栏 %.0f x %.0f)" %
              (S + 2 * R, 2 * R, longl, shortl))

    n = int(dist_target / step) + 1
    pts = []
    for i in range(n):
        s = i * step
        ex, ny = track_point(s, S, R, u, v)
        w = wobble * (0.62 * math.sin(s * 0.09) + 0.38 * math.sin(s * 0.031 + 1.7))
        r = math.hypot(ex, ny)
        if r > 1e-6:
            ex += ex / r * w
            ny += ny / r * w
        lat = lat0 + ny / M_LAT
        lng = lng0 + ex / kx
        pts.append((lat, lng))

    # 速度曲线：起收 20% 减速 + ±4% 起伏，硬约束在 3'30"~10'00"
    base_v = 1000.0 / pace
    out = []
    t = 0.0
    total = (len(pts) - 1) * step
    for idx, (lat, lng) in enumerate(pts):
        d = idx * step
        ramp = min(1.0, d / 60.0) * min(1.0, max(0.0, (total - d) / 60.0))
        ramp = 0.80 + 0.20 * ramp
        ripple = 1.0 + 0.04 * math.sin(d / 130.0)
        v = max(1.85, min(3.40, base_v * ramp * ripple))
        if idx:
            t += step / v
        out.append({"lat": round(lat, 7), "lng": round(lng, 7),
                    "distance": round(d, 1), "t": round(t, 2)})
    return out, (lat0, lng0)


def stats(points, poly):
    gaps, speeds = [], []
    for a, b in zip(points, points[1:]):
        dlat = (b["lat"] - a["lat"]) * M_LAT
        dlng = (b["lng"] - a["lng"]) * m_per_lng(a["lat"])
        gaps.append(math.hypot(dlat, dlng))
        dt = b["t"] - a["t"]
        if dt > 0:
            speeds.append(gaps[-1] / dt)
    total = points[-1]["distance"]
    dur = points[-1]["t"]
    out_cnt = sum(1 for p in points if not inside((p["lat"], p["lng"]), poly))
    return {
        "points": len(points), "distance_m": total, "duration_s": dur,
        "pace_s_per_km": dur / total * 1000 if total else 0,
        "gap_min": min(gaps), "gap_max": max(gaps),
        "speed_min": min(speeds) if speeds else 0, "speed_max": max(speeds) if speeds else 0,
        "outside": out_cnt,
    }


def main():
    cfg = xbd_config.load()
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", type=float, default=2750.0)
    ap.add_argument("--pace", type=float, default=366.0, help="平均配速 秒/公里")
    ap.add_argument("--step", type=float, default=1.2, help="点间距 米")
    ap.add_argument("--lane", type=float, default=1.2, help="离内圈的距离(米)")
    ap.add_argument("--wobble", type=float, default=0.3)
    ap.add_argument("--straight", type=float, default=85.0, help="直道长度(米)")
    ap.add_argument("--radius", type=float, default=33.0, help="半圆半径(米)")
    ap.add_argument("--out", default=os.path.join("out", "route_track.json"))
    ap.add_argument("--config", default=None)
    args = ap.parse_args()

    if args.config:
        cfg = xbd_config.load(args.config)
    poly = xbd_config.fence_polygon(cfg)

    pts, center = build(args.dist, args.pace, args.step, args.lane,
                        args.wobble, args.straight, args.radius, poly)
    st = stats(pts, poly)

    print("\n=== 结果 ===")
    print("  点数 %d  里程 %.0fm  用时 %.0fs (%.1f 分)  配速 %.0f\"/km"
          % (st["points"], st["distance_m"], st["duration_s"],
             st["duration_s"] / 60, st["pace_s_per_km"]))
    print("  点间距 min=%.2f max=%.2f m   速度 %.2f~%.2f m/s"
          % (st["gap_min"], st["gap_max"], st["speed_min"], st["speed_max"]))
    print("  配速区间 %.0f\"~%.0f\"/km" % (1000 / st["speed_max"], 1000 / st["speed_min"]))
    print("  围栏内: %d/%d 点  越界 %d" % (st["points"] - st["outside"], st["points"], st["outside"]))

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    data = {"meta": {"generator": "gen_track.py", "shape": "track400",
                     "center": {"lat": center[0], "lng": center[1]},
                     "straight_m": args.straight, "radius_m": args.radius,
                     "lane": args.lane, "distance_m": round(st["distance_m"], 1),
                     "duration_s": round(st["duration_s"], 1),
                     "avg_pace_s_per_km": round(st["pace_s_per_km"], 1),
                     "point_count": st["points"]},
            "points": pts}
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    print("\n  已写出 %s" % args.out)


if __name__ == "__main__":
    main()
