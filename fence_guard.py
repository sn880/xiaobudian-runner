# -*- coding: utf-8 -*-
"""
fence_guard.py —— 持续把 map_location.xml 钉在围栏内。

如果不想改 /system/etc/hosts 封高德域名，可以用这个守护进程每 0.25s
重写一次缓存文件；但更稳的做法仍是封域名 + set_fence.py。

用法
  python fence_guard.py                       # 默认钉到 config.json 的起点，持续 1800s
  python fence_guard.py LAT LNG 1800
"""
from __future__ import annotations

import argparse
import os
import time

import xbd_config
from device import Device
from set_fence import xml_content


def main():
    cfg = xbd_config.load()
    sp = xbd_config.start_point(cfg)
    ap = argparse.ArgumentParser()
    ap.add_argument("lat", nargs="?", type=float, default=sp[0])
    ap.add_argument("lng", nargs="?", type=float, default=sp[1])
    ap.add_argument("duration", nargs="?", type=float, default=1800.0)
    args = ap.parse_args()

    device = Device(cfg)
    device.prepare_root()
    uid = device.app_uid() or "10042"
    xml_path = "/data/data/%s/shared_prefs/map_location.xml" % device.package

    local_xml = os.path.join(xbd_config.out_dir(), "_guard_ml.xml")
    with open(local_xml, "w", encoding="utf-8", newline="\n") as f:
        f.write(xml_content(args.lat, args.lng))
    remote_tmp = "/data/local/tmp/xbd_guard_ml.xml"
    device.push(local_xml, remote_tmp)

    print("围栏守护启动：钉在 %.6f,%.6f  持续 %.0fs" % (args.lat, args.lng, args.duration))
    t0 = time.time()
    n = 0
    while time.time() - t0 < args.duration:
        device.shell("cp %s %s; chown %s:%s %s; chmod 660 %s"
                     % (remote_tmp, xml_path, uid, uid, xml_path, xml_path))
        n += 1
        if n % 40 == 0:
            print("  已重写 %d 次 (%.0fs)" % (n, time.time() - t0))
        time.sleep(0.25)
    print("守护结束，共重写 %d 次" % n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
