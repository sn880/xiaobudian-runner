# -*- coding: utf-8 -*-
"""
fence_check.py —— 用 App 里的真实围栏多边形校验点位 / 路线。

校验项
  · 路线所有点都在围栏内
  · 起点与配置的固定点距离 < 2m
  · 最大点间距 < 2.5m（防止 GPS 闪现）
  · 总里程 / 配速落在 config.rules 区间内

用法
  python fence_check.py                       # 检查 out/route_credit.json
  python fence_check.py out/route_credit.json
退出码 0 = 全部通过，1 = 有不通过项。
"""
from __future__ import annotations

import json
import math
import os
import sys

import xbd_config

M_LAT = 111320.0


def inside(pt, poly) -> bool:
    """射线法。"""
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


def edge_dist(pt, poly) -> float:
    """到多边形各边的最短距离（米）。"""
    best = 1e9
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        ax = (a[1] - pt[1]) * M_LAT * math.cos(math.radians(pt[0]))
        ay = (a[0] - pt[0]) * M_LAT
        bx = (b[1] - pt[1]) * M_LAT * math.cos(math.radians(pt[0]))
        by = (b[0] - pt[0]) * M_LAT
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        t = 0.0 if l2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / l2))
        best = min(best, math.hypot(ax + t * dx, ay + t * dy))
    return best


def validate(route: dict, cfg: dict) -> tuple[bool, list[str]]:
    """返回 (是否通过, 失败原因列表)。"""
    errors: list[str] = []
    poly = xbd_config.fence_polygon(cfg)
    sp = xbd_config.start_point(cfg)
    rules = cfg["rules"]
    pts = route.get("points") or []
    if len(pts) < 10:
        return False, ["路线点不足 10 个"]

    out_pts = [p for p in pts if not inside((p["lat"], p["lng"]), poly)]
    if out_pts:
        errors.append("越界点 %d 个" % len(out_pts))

    d0 = math.hypot((pts[0]["lat"] - sp[0]) * M_LAT,
                    (pts[0]["lng"] - sp[1]) * M_LAT * math.cos(math.radians(sp[0])))
    if d0 > 2.0:
        errors.append("起点距固定点 %.1f m（应 < 2m）" % d0)

    gaps = [math.hypot((b["lat"] - a["lat"]) * M_LAT,
                       (b["lng"] - a["lng"]) * M_LAT * math.cos(math.radians(a["lat"])))
            for a, b in zip(pts, pts[1:])]
    if max(gaps) >= 2.5:
        errors.append("最大点间距 %.2f m（应 < 2.5m）" % max(gaps))

    total = pts[-1].get("distance", 0.0)
    dur = pts[-1].get("t", 0.0)
    if total < rules["min_distance_m"]:
        errors.append("里程 %.0fm < 下限 %d" % (total, rules["min_distance_m"]))
    if dur > 0 and total > 0:
        pace = dur / total * 1000
        if not (rules["pace_min_s"] <= pace <= rules["pace_max_s"]):
            errors.append("配速 %.0f\"/km 不在 %d~%d 区间"
                          % (pace, rules["pace_min_s"], rules["pace_max_s"]))
    return (len(errors) == 0), errors


def main():
    cfg = xbd_config.load()
    poly = xbd_config.fence_polygon(cfg)
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join("out", "route_credit.json")

    print("=== 围栏 ===")
    lat0 = sum(p[0] for p in poly) / len(poly)
    lng0 = sum(p[1] for p in poly) / len(poly)
    print("  中心 %.6f,%.6f  顶点数 %d" % (lat0, lng0, len(poly)))
    for i, p in enumerate(poly):
        q = poly[(i + 1) % len(poly)]
        d = math.hypot((q[0] - p[0]) * M_LAT,
                       (q[1] - p[1]) * M_LAT * math.cos(math.radians(p[0])))
        print("  边 %d: %.0fm" % (i + 1, d))

    for c in cfg["checkpoints"]:
        pt = (float(c["lat"]), float(c["lng"]))
        print("  %-10s %.6f,%.6f  %s  离边界 %.1fm" %
              (c.get("name", "checkpoint"), pt[0], pt[1],
               "在内" if inside(pt, poly) else "在外", edge_dist(pt, poly)))

    if not os.path.exists(path):
        print("\n路线文件不存在: %s（先生成 route_credit.json）" % path)
        return 1

    with open(path, encoding="utf-8") as f:
        route = json.load(f)
    ok, errors = validate(route, cfg)
    pts = route.get("points", [])
    print("\n=== 路线 %s：%d 点 ===" % (path, len(pts)))
    if pts:
        total = pts[-1].get("distance", 0)
        dur = pts[-1].get("t", 0)
        print("  里程 %.0fm  用时 %.0fs  配速 %.0f\"/km"
              % (total, dur, (dur / total * 1000) if total else 0))
    if ok:
        print("  校验: 通过")
        return 0
    print("  校验: 不通过")
    for e in errors:
        print("   - " + e)
    return 1


if __name__ == "__main__":
    sys.exit(main())
