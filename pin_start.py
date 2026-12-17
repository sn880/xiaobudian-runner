# -*- coding: utf-8 -*-
"""
pin_start.py —— 把 GPS 钉到路线起点（不加任何偏移）。

用法
  python pin_start.py
  python pin_start.py out/route_credit.json
"""
from __future__ import annotations

import argparse
import json
import os
import time

import xbd_config
from device import Device


def main():
    cfg = xbd_config.load()
    ap = argparse.ArgumentParser()
    ap.add_argument("route", nargs="?", default=os.path.join("out", "route_credit.json"))
    args = ap.parse_args()

    with open(args.route, encoding="utf-8") as f:
        p0 = json.load(f)["points"][0]
    lat, lng = p0["lat"], p0["lng"]

    device = Device(cfg)
    for _ in range(3):
        device.mumu_tool_location(lat, lng)
        time.sleep(0.4)

    print("已钉 GPS: %.6f, %.6f" % (lat, lng))
    g = device.read_gps()
    if g:
        print("dumpsys 读数: %.6f,%.6f" % g)
    else:
        print("dumpsys 暂无定位（App 未请求定位时正常）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
