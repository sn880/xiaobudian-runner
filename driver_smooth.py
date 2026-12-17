#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
driver_smooth.py —— 按真实时间平滑推动 MuMu GPS（不闪现）。

关键点
  · 点间距默认 1.2m，按墙钟时间匀速推进，绝不跳点
  · --approach 先把 GPS 从当前位置"走过去"到起点（起跑前做，避免开局一条直线）
  · 发送失败/落后时会跳过该点，单次突进不超过 --max-lead（默认 2.5m）
  · 不加任何坐标偏移（tool location 写什么，App 就显示什么）

用法
  1) 起跑前把 GPS 平滑走到起点（App 还停在开始页时执行）
     python driver_smooth.py --approach
  2) 起跑后按真实时间跑完路线
     python driver_smooth.py --route out/route_credit.json
"""
from __future__ import annotations

import argparse
import json
import math
import os
import time

import xbd_config
from device import Device


def dist(a, b) -> float:
    m_lat = 111320.0
    dlat = (b[0] - a[0]) * m_lat
    dlng = (b[1] - a[1]) * m_lat * math.cos(math.radians(a[0]))
    return math.hypot(dlat, dlng)


def fmt(t: float) -> str:
    t = int(max(0, t))
    return "%d:%02d" % (t // 60, t % 60)


def approach(device: Device, target, speed=1.35, step=1.0, verbose=True):
    """从当前 GPS 平滑走到 target，避免起跑瞬间一条长直线。"""
    cur = device.read_gps()
    if not cur:
        if verbose:
            print("  读不到当前 GPS，直接设到起点")
        device.mumu_tool_location(target[0], target[1])
        return
    d = dist(cur, target)
    if verbose:
        print("  当前位置 %.6f,%.6f  距起点 %.1f m" % (cur[0], cur[1], d))
    if d < 1.0:
        device.mumu_tool_location(target[0], target[1])
        return

    n = max(1, int(d / step))
    t0 = time.time()
    for i in range(1, n + 1):
        f = i / n
        lat = cur[0] + (target[0] - cur[0]) * f
        lng = cur[1] + (target[1] - cur[1]) * f
        device.mumu_tool_location(lat, lng)
        want = t0 + d / speed * f
        now = time.time()
        if want > now:
            time.sleep(want - now)
        if verbose and (i % 10 == 0 or i == n):
            print("    接近中 %3d/%d  %.6f,%.6f  剩余 %.1f m" %
                  (i, n, lat, lng, dist((lat, lng), target)))
    device.mumu_tool_location(target[0], target[1])
    if verbose:
        print("  已到达起点，耗时 %s" % fmt(time.time() - t0))


def main():
    cfg = xbd_config.load()
    ap = argparse.ArgumentParser()
    ap.add_argument("--route", default=os.path.join("out", "route_credit.json"))
    ap.add_argument("--approach", action="store_true", help="只做接近起点，不跑主循环")
    ap.add_argument("--approach-speed", type=float, default=1.35, help="接近时速度 m/s")
    ap.add_argument("--limit-sec", type=float, default=0, help="只跑前 N 秒（测试用）")
    ap.add_argument("--offset-t", type=float, default=0.0, help="从第 N 秒开始（续跑）")
    ap.add_argument("--report-every", type=float, default=20.0, help="每 N 秒打印一次")
    ap.add_argument("--max-lead", type=float, default=2.5, help="单次最大突进距离(米)")
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    with open(args.route, encoding="utf-8") as f:
        trk = json.load(f)
    meta = trk.get("meta", {})
    pts = trk["points"]
    if len(pts) < 10:
        print("轨迹点不足")
        return 1

    total_m = pts[-1]["distance"]
    total_s = pts[-1]["t"]
    print("路线 %s" % args.route)
    print("  %.0f m / %s / %d 点 / 平均配速 %.0f\"/km" %
          (total_m, fmt(total_s), len(pts), meta.get("avg_pace_s_per_km", 0)))

    device = Device(cfg)
    if args.approach:
        approach(device, (pts[0]["lat"], pts[0]["lng"]), args.approach_speed)
        return 0

    if args.dry:
        for p in pts[:5]:
            print("   ", p["lat"], p["lng"], p["t"])
        print("   ... dry")
        return 0

    # 主循环：按 t 推进
    t_start = time.time() - args.offset_t
    last_report = -1e9
    sent = 0
    prev = None
    skipped = 0

    for p in pts:
        if p["t"] < args.offset_t:
            continue
        want = t_start + p["t"]
        now = time.time()
        if want > now:
            time.sleep(want - now)

        if prev is not None:
            d = dist(prev, (p["lat"], p["lng"]))
            if d > args.max_lead:
                skipped += 1
                continue

        device.mumu_tool_location(p["lat"], p["lng"])
        prev = (p["lat"], p["lng"])
        sent += 1

        elapsed = p["t"] - args.offset_t
        if elapsed - last_report >= args.report_every:
            last_report = elapsed
            g = device.read_gps()
            gtxt = "%.6f,%.6f" % g if g else "n/a"
            actual = elapsed if elapsed > 0 else 1e-9
            pace = actual / max(p["distance"], 1e-9) * 1000
            print("  [%s/%s] %6.0f m  配速 %.0f\"/km  GPS %s" %
                  (fmt(elapsed), fmt(total_s - args.offset_t), p["distance"], pace, gtxt))

        if args.limit_sec and elapsed >= args.limit_sec:
            print("  到 --limit-sec %.0fs 停" % args.limit_sec)
            break

    print("完成：发送 %d 点，跳过突进 %d 点，耗时 %s" %
          (sent, skipped, fmt(time.time() - t_start - args.offset_t)))
    print("提示：回放结束后请在 App 里结束并提交。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
