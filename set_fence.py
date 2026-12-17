# -*- coding: utf-8 -*-
"""
set_fence.py —— 把高德定位缓存（map_location.xml）钉到围栏内的固定点。

背景
  App 启动时高德 SDK 可能还没定位成功，会先用 shared_prefs/map_location.xml
  里的上一次定位判围栏；那个值常常落在围栏外，于是提示「在有效范围外」。
  做法是先 force-stop，再用 adb push 写 XML（不用 shell echo，避免转义损坏），
  chown 成 App 的 uid，chmod 660。配合 /system/etc/hosts 封住高德定位域名
  （见 examples/hosts.txt），缓存就不会被 SDK 改写。

用法
  python set_fence.py                 # 使用 config.json 的 start_point
  python set_fence.py LAT LNG
"""
from __future__ import annotations

import argparse
import os
import subprocess

import xbd_config
from device import Device

XML_REMOTE = "/data/local/tmp/xbd_map_location.xml"


def xml_content(lat: float, lng: float) -> str:
    return (
        "<?xml version='1.0' encoding='utf-8' standalone='yes' ?>\n"
        "<map>\n"
        "    <string name=\"gLat\">%.7f</string>\n"
        "    <string name=\"gLon\">%.7f</string>\n"
        "</map>\n" % (lat, lng)
    )


def main():
    cfg = xbd_config.load()
    sp = xbd_config.start_point(cfg)
    ap = argparse.ArgumentParser()
    ap.add_argument("lat", nargs="?", type=float, default=sp[0])
    ap.add_argument("lng", nargs="?", type=float, default=sp[1])
    ap.add_argument("--start-app", action="store_true", help="写完顺手启动 App")
    args = ap.parse_args()

    device = Device(cfg)
    if not device.adb_online():
        print("adb 未连接 %s，先启动模拟器并 adb connect" % device.serial)
        return 1
    device.prepare_root()
    uid = device.app_uid() or "10042"
    xml_path = "/data/data/%s/shared_prefs/map_location.xml" % device.package

    out_dir = xbd_config.out_dir()
    local_xml = os.path.join(out_dir, "_ml.xml")
    with open(local_xml, "w", encoding="utf-8", newline="\n") as f:
        f.write(xml_content(args.lat, args.lng))

    device.shell("am force-stop %s" % device.package)
    if not device.push(local_xml, XML_REMOTE):
        print("push 失败: %s" % local_xml)
        return 1
    device.shell("cp %s %s" % (XML_REMOTE, xml_path))
    device.shell("chown %s:%s %s" % (uid, uid, xml_path))
    device.shell("chmod 660 %s" % xml_path)

    out = device.shell("cat %s" % xml_path)
    ok = ("%.7f" % args.lat) in out and ("%.7f" % args.lng) in out
    print("写入 %.6f,%.6f -> %s" % (args.lat, args.lng, xml_path))
    print("校验:", "OK" if ok else "失败")
    if args.start_app:
        device.start_app()
        print("已启动 App")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
