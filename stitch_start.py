# -*- coding: utf-8 -*-
"""
stitch_start.py —— 把路线起点接到固定点（默认取 config.json 的 start_point）。

为什么
  学分跑要求从固定点附近开始。跑道参数起点不一定正好在固定点上，
  直接开跑会出现"起点 → 操场"的一次跳跃（闪现）。这里在固定点和
  路线最近点之间插一段 1.2m 等距的接驳段，全程平滑。

用法
  python stitch_start.py --route out/route_track.json
  python stitch_start.py --route out/route_track.json --lat LAT --lng LNG
"""
from __future__ import annotations

import argparse
import json
import math
import os

import xbd_config

M_LAT = 111320.0


def _m_lng(lat: float) -> float:
    return M_LAT * math.cos(math.radians(lat))


def dist(a, b) -> float:
    return math.hypot((b[0] - a[0]) * M_LAT, (b[1] - a[1]) * _m_lng(a[0]))


def stitch(points, start, step=1.2, pace=366.0, target_dist=None):
    """在 points 前接一段从 start 到最近点的平滑接驳，返回 (out_points, gap, best_i)。

    target_dist 给定时，在输出末尾截断到不超过该里程（用于精确控制最终路线长度）。
    """
    # 找路线里离固定点最近的点
    best_i, best_d = 0, 1e9
    for i, p in enumerate(points):
        d = dist(start, (p["lat"], p["lng"]))
        if d < best_d:
            best_i, best_d = i, d

    first = points[best_i]
    gap = dist(start, (first["lat"], first["lng"]))
    conn = []
    if gap > 0.01:
        n = max(1, int(round(gap / step)))
        for k in range(n):
            f = k / float(n)
            conn.append({
                "lat": round(start[0] + (first["lat"] - start[0]) * f, 7),
                "lng": round(start[1] + (first["lng"] - start[1]) * f, 7),
            })

    # 从最近点取到路线末尾；底稿要留够余量（建议 --dist 7000），再由 target_dist 截断
    track_seq = [first]
    track_seq.extend(points[best_i + 1:])

    base_v = 1000.0 / pace
    out = []
    d = 0.0
    tt = 0.0
    prev = None
    seq = conn + [{"lat": p["lat"], "lng": p["lng"]} for p in track_seq]
    for p in seq:
        if prev is not None:
            gap_m = dist((prev["lat"], prev["lng"]), (p["lat"], p["lng"]))
            d += gap_m
            v = max(1.85, min(3.40, base_v))
            tt += gap_m / v
        out.append({"lat": p["lat"], "lng": p["lng"],
                    "distance": round(d, 1), "t": round(tt, 2)})
        prev = p
    if target_dist and out[-1]["distance"] > target_dist:
        trimmed = [p for p in out if p["distance"] <= target_dist]
        out = trimmed if len(trimmed) >= 10 else out
    return out, gap, best_i


def main():
    cfg = xbd_config.load()
    sp = xbd_config.start_point(cfg)
    ap = argparse.ArgumentParser()
    ap.add_argument("--route", default=os.path.join("out", "route_track.json"))
    ap.add_argument("--lat", type=float, default=sp[0])
    ap.add_argument("--lng", type=float, default=sp[1])
    ap.add_argument("--step", type=float, default=1.2)
    ap.add_argument("--pace", type=float, default=366.0)
    ap.add_argument("--dist", type=float, default=2802.0,
                    help="最终路线里程上限（米）；0 表示不截断")
    ap.add_argument("--out", default=os.path.join("out", "route_credit.json"))
    args = ap.parse_args()

    with open(args.route, encoding="utf-8") as f:
        t = json.load(f)
    pts = t["points"]
    start = (args.lat, args.lng)

    out, gap, best_i = stitch(pts, start, args.step, args.pace,
                              target_dist=args.dist if args.dist > 0 else None)
    total = out[-1]["distance"]
    dur = out[-1]["t"]
    gaps = [dist((a["lat"], a["lng"]), (b["lat"], b["lng"])) for a, b in zip(out, out[1:])]

    print("路线最近点 index=%d 接驳距离 %.1f m" % (best_i, gap))
    print("\n=== 结果 ===")
    print("  点数 %d  里程 %.0fm  用时 %.0fs (%.1f 分)  配速 %.0f\"/km"
          % (len(out), total, dur, dur / 60, dur / total * 1000))
    print("  起点 %.6f,%.6f (= 固定点)" % (out[0]["lat"], out[0]["lng"]))
    print("  点间距 min=%.2f max=%.2f m" % (min(gaps), max(gaps)))

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    data = {"meta": {**t.get("meta", {}),
                     "generator": "stitch_start.py",
                     "start_point": {"lat": start[0], "lng": start[1]},
                     "distance_m": round(total, 1),
                     "duration_s": round(dur, 1),
                     "avg_pace_s_per_km": round(dur / total * 1000, 1),
                     "point_count": len(out)},
            "points": out}
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    print("  已写出 %s" % args.out)


if __name__ == "__main__":
    main()
