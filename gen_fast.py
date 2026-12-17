# -*- coding: utf-8 -*-
"""
gen_fast.py —— 匀速路线生成器（用于休闲跑刷里程 / 配速测试）。

和 gen_track.py 的区别
  · 不 clamp 到 3.40 m/s，支持任意配速
  · 全程匀速（去掉起收减速 ramp），配速精确
  · 点间距按调用开销自动匹配，保证真实速度 == 目标速度

用法
  python gen_fast.py --dist 3000 --pace 360 --step 1.7 --out out/route_fast.json
"""
from __future__ import annotations

import argparse
import json
import math
import os

import xbd_config
from gen_track import fence_frame, inside, M_LAT, m_per_lng, track_point


def main():
    cfg = xbd_config.load()
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", type=float, default=3000.0)
    ap.add_argument("--pace", type=float, default=360.0, help="目标配速秒/公里")
    ap.add_argument("--step", type=float, default=1.7, help="点间距米")
    ap.add_argument("--lane", type=float, default=1.2)
    ap.add_argument("--wobble", type=float, default=0.25)
    ap.add_argument("--straight", type=float, default=85.0)
    ap.add_argument("--radius", type=float, default=33.0)
    ap.add_argument("--out", default=os.path.join("out", "route_fast.json"))
    args = ap.parse_args()

    poly = xbd_config.fence_polygon(cfg)
    (lat0, lng0), u, v, longl, shortl = fence_frame(poly)
    kx = m_per_lng(lat0)
    R = args.radius + args.lane
    S = args.straight
    L = 2 * S + 2 * math.pi * R

    v_target = 1000.0 / args.pace
    print("围栏: 长 %.0fm 短 %.0fm" % (longl, shortl))
    print("跑道: 单圈 %.1fm 需 %.2f 圈" % (L, args.dist / L))
    print("目标配速 %.0f\"/km = %.2f m/s = %.1f km/h" %
          (args.pace, v_target, v_target * 3.6))
    print("点间距 %.2fm -> 点间隔 %.0fms -> %d 点" %
          (args.step, args.step / v_target * 1000, int(args.dist / args.step)))

    n = int(args.dist / args.step) + 1
    pts = []
    t = 0.0
    for i in range(n):
        s = i * args.step
        ex, ny = track_point(s, S, R, u, v)
        w = args.wobble * (0.62 * math.sin(s * 0.09) + 0.38 * math.sin(s * 0.031 + 1.7))
        r = math.hypot(ex, ny)
        if r > 1e-6:
            ex += ex / r * w
            ny += ny / r * w
        lat = lat0 + ny / M_LAT
        lng = lng0 + ex / kx
        if i:
            t += args.step / v_target
        pts.append({"lat": round(lat, 7), "lng": round(lng, 7),
                    "distance": round(i * args.step, 1),
                    "t": round(t, 2)})

    total = pts[-1]["distance"]
    dur = pts[-1]["t"]
    print("=== 结果 ===")
    print("  点数 %d  里程 %.0f m (%.1f km)  用时 %.0f s (%.1f 分钟)" %
          (len(pts), total, total / 1000, dur, dur / 60))

    out_cnt = sum(1 for p in pts if not inside((p["lat"], p["lng"]), poly))
    print("  围栏内 %d/%d 越界 %d" % (len(pts) - out_cnt, len(pts), out_cnt))

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    data = {"meta": {"generator": "gen_fast.py", "pace_s_per_km": args.pace,
                     "step_m": args.step, "distance_m": round(total, 1),
                     "duration_s": round(dur, 1), "point_count": len(pts)},
            "points": pts}
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    print("  已写出 %s" % args.out)


if __name__ == "__main__":
    main()
