# -*- coding: utf-8 -*-
"""
ui_flow.py —— 辅助点击流程（实验性）。

坐标基于 1080x1920 @ 480dpi 的 MuMu 12 + 小步点 v2.6.6 实测；
换分辨率/版本后请用 uiautomator 或抓屏重新标定，并更新 config.json 的 ui 段。
Flutter 页面拿不到稳定的控件树，脚本只做"按坐标点一下"，关键节点仍建议肉眼确认。

用法
  python ui_flow.py density           # 设成 480 dpi
  python ui_flow.py start             # 首页 → 跑步 → 播放键（开始）
  python ui_flow.py finish            # 面板 → 暂停 → 长按结束 → 确认
"""
from __future__ import annotations

import argparse
import time

import xbd_config
from device import Device


def tap(device: Device, xy, wait_ms: int):
    device.shell("input tap %d %d" % (int(xy[0]), int(xy[1])))
    time.sleep(wait_ms / 1000.0)


def longpress(device: Device, spec, wait_ms: int):
    x, y, dur = spec
    device.shell("input swipe %d %d %d %d %d" % (int(x), int(y), int(x), int(y), int(dur)))
    time.sleep(wait_ms / 1000.0)


def main():
    cfg = xbd_config.load()
    ui = cfg["ui"]
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["density", "start", "finish"])
    ap.add_argument("--wait", type=int, default=1500, help="每步之间等待毫秒")
    args = ap.parse_args()

    device = Device(cfg)
    if args.action == "density":
        device.shell("wm density %s" % ui.get("density", 480))
        print("density ->", ui.get("density", 480))
        return 0

    if args.action == "start":
        tap(device, ui["tap_run_fab"], args.wait)
        tap(device, ui["tap_play"], args.wait)
        print("已点击 跑步按钮 → 播放键。确认当前 Activity 是 RunAdvancedActivity。")
        print("若弹出「不在有效时间/范围」说明环境中有一项不满足，见 docs/TROUBLESHOOTING.md")
        return 0

    if args.action == "finish":
        tap(device, ui["tap_panel"], args.wait)
        tap(device, ui["tap_pause"], args.wait)
        longpress(device, ui["longpress_end"], args.wait)
        tap(device, ui["tap_confirm_end"], args.wait)
        print("已完成 结束→确认 点击序列。请在 App 里确认「本次跑步已满足所有要求！」。")
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
