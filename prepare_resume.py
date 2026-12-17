# -*- coding: utf-8 -*-
"""
prepare_resume.py —— 从 route_credit 的末点无缝续接一条补里程路线。

背景
  App 在 GPS 掉星时会丢弃部分点，导致它认定的里程比推送的少（实测约 80%）。
  2802m 的路线跑完，App 可能只认 2.2~2.4km，差一点到 2500m。
做法
  以路线末点为起点，重新生成一条跑道形状的短路，位置完全连续。

用法
  python prepare_resume.py 1600
"""
from __future__ import annotations

import argparse
import json
import math
import os

import xbd_config
import gen_track
import stitch_start

M_LAT = 111320.0


def main():
    cfg = xbd_config.load()
    ap = argparse.ArgumentParser()
    ap.add_argument("dist", nargs="?", type=float, default=1600.0)
    ap.add_argument("--src", default=os.path.join("out", "route_credit.json"))
    ap.add_argument("--out", default=os.path.join("out", "route_resume.json"))
    args = ap.parse_args()

    with open(args.src, encoding="utf-8") as f:
        src = json.load(f)
    last = src["points"][-1]
    lat, lng = last["lat"], last["lng"]
    print("原路线末点 %.7f,%.7f (%.0f m, %.0f s)" %
          (lat, lng, last["distance"], last["t"]))

    poly = xbd_config.fence_polygon(cfg)
    base, _ = gen_track.build(args.dist, 366.0, 1.2, 1.2, 0.3, 85.0, 33.0, poly, verbose=False)
    out, gap, _ = stitch_start.stitch(base, (lat, lng), step=1.2, pace=366.0)

    p = out
    d0 = math.hypot((p[0]["lat"] - lat) * M_LAT,
                    (p[0]["lng"] - lng) * M_LAT * math.cos(math.radians(lat)))
    gaps = max(math.hypot((b["lat"] - a["lat"]) * M_LAT,
                          (b["lng"] - a["lng"]) * M_LAT * math.cos(math.radians(a["lat"])))
               for a, b in zip(p, p[1:]))
    print("续跑路线: %d 点 / %.0f m / %.0f s / 首点距末点 %.1f m" %
          (len(p), p[-1]["distance"], p[-1]["t"], d0))
    print("最大点间距 %.2f m（应 < 2.5）" % gaps)

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    data = {"meta": {**src.get("meta", {}), "generator": "prepare_resume.py",
                     "distance_m": round(p[-1]["distance"], 1),
                     "duration_s": round(p[-1]["t"], 1),
                     "avg_pace_s_per_km": round(p[-1]["t"] / p[-1]["distance"] * 1000, 1),
                     "point_count": len(p)},
            "points": p}
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    print("已写出 %s" % args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
