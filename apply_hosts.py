# -*- coding: utf-8 -*-
"""
apply_hosts.py —— 在模拟器的 /system/etc/hosts 里封掉高德定位域名。

高德 SDK 会把 map_location.xml 改写成它自己的网络定位（常落在围栏外），
封掉 apilocate.amap.com / restsdk.amap.com / mobile.amap.com / a.amap.com
之后，set_fence.py 钉进去的坐标才不会被覆盖。

用法
  python apply_hosts.py           # 追加缺失的条目（需 adb root）
  python apply_hosts.py --check   # 只检查是否已存在
"""
from __future__ import annotations

import argparse

import xbd_config
from device import Device

ENTRIES = [
    ("apilocate.amap.com", "127.0.0.1 apilocate.amap.com"),
    ("restsdk.amap.com", "127.0.0.1 restsdk.amap.com"),
    ("mobile.amap.com", "127.0.0.1 mobile.amap.com"),
    ("a.amap.com", "127.0.0.1 a.amap.com"),
]


def main():
    cfg = xbd_config.load()
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    device = Device(cfg)
    if not device.adb_online():
        print("adb 未连接 %s" % device.serial)
        return 1
    device.prepare_root()

    current = device.shell("cat /system/etc/hosts")
    missing = [(host, line) for host, line in ENTRIES if host not in current]
    if not missing:
        print("hosts 已包含全部高德域名条目")
        return 0
    if args.check:
        for _, line in missing:
            print("缺失:", line)
        return 1

    device.shell("mount -o rw,remount /system 2>/dev/null; "
                 "mount -o rw,remount / 2>/dev/null; true")
    for host, line in missing:
        device.shell("grep -q '%s' /system/etc/hosts || echo '%s' >> /system/etc/hosts"
                     % (host, line))
    after = device.shell("cat /system/etc/hosts")
    ok = all(host in after for host, _ in ENTRIES)
    print("写入 hosts:", "OK" if ok else "失败（/system 可能只读）")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
