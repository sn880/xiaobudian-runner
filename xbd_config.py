# -*- coding: utf-8 -*-
"""统一配置模块。

默认读取同目录下的 config.json；找不到就使用内置的**示例占位坐标**（不指向任何真实校区）。
也可以用环境变量 XBD_CONFIG 指向别的配置文件。

所有脚本都通过 ``load()`` 拿配置，因此换校区 / 换模拟器路径只需要改 config.json。
运行前请从自己设备的 mmkv（sp_geo_fence / 打卡点列表）读取真实坐标填入 config.json，
不要把真实校区坐标提交到公开仓库。
"""
from __future__ import annotations

import copy
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------------------
# 默认配置：以下 fence / checkpoints / start_point / center 均为**虚构示例坐标**，
# 只用于让脚本和自检开箱可跑，不代表任何真实学校或场地。请替换成你自己的数据。
# ---------------------------------------------------------------------------
DEFAULTS = {
    "adb_serial": "127.0.0.1:16384",
    "mumu_manager": r"D:\Program Files\Netease\MuMuPlayer-12.0\nx_main\MuMuManager.exe",
    "mumu_instance": 0,
    "package": "run.xbud.android",
    "launch_activity": "run.xbud.android/.mvp.ui.other.SplashActivity",
    "hal_main": "/vendor/bin/hw/android.hardware.sensors@2.1-service.multihal",
    "hal_impl": "/system/vendor/lib64/hw/android.hardware.sensors@2.1-impl.kona.so",
    "hal_backup": "/vendor/bin/hw/sensors_hal.real",
    "hal_lib_dir": "/vendor/lib64",
    "hal_service": "vendor.sensors-hal-2-1-multihal",
    "fence": [
        {"lat": 30.000918, "lng": 120.001123},
        {"lat": 29.99869, "lng": 120.000312},
        {"lat": 29.999082, "lng": 119.998877},
        {"lat": 30.00131, "lng": 119.999688},
    ],
    "checkpoints": [
        {"pid": 10001, "name": "示例打卡点1", "lat": 30.00048, "lng": 120.000284},
        {"pid": 10002, "name": "示例打卡点2", "lat": 29.999916, "lng": 120.000339},
        {"pid": 10003, "name": "示例打卡点3", "lat": 29.999468, "lng": 119.999925},
        {"pid": 10004, "name": "示例打卡点4", "lat": 29.999755, "lng": 119.999615},
        {"pid": 10005, "name": "示例打卡点5", "lat": 30.000381, "lng": 119.999837},
    ],
    "start_point": {"lat": 29.999916, "lng": 120.000339},
    "center": {"lat": 30.0, "lng": 120.0},
    "rules": {
        "min_distance_m": 2500,
        "pace_min_s": 210,
        "pace_max_s": 600,
        "step_freq_min": 50,
        "step_freq_max": 300,
    },
    # 1080x1920 @ 480dpi 下的实测点击坐标（见 docs/GUIDE.md）
    "ui": {
        "density": 480,
        "tap_run_fab": [540, 1812],
        "tap_play": [540, 1715],
        "tap_panel": [95, 1388],
        "tap_pause": [540, 1652],
        "longpress_end": [352, 1680, 2500],
        "tap_confirm_end": [282, 1785],
    },
    "warmup_ms": 300,
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def config_path() -> str:
    return os.environ.get("XBD_CONFIG") or os.path.join(HERE, "config.json")


def load(path: str | None = None) -> dict:
    """加载配置：内置默认值 <- config.json <- 显式 path。"""
    cfg = copy.deepcopy(DEFAULTS)
    candidate = path or config_path()
    if candidate and os.path.exists(candidate):
        with open(candidate, encoding="utf-8") as f:
            cfg = _deep_merge(cfg, json.load(f))
    return cfg


def fence_polygon(cfg: dict) -> list[tuple[float, float]]:
    """返回 [(lat, lng), ...] 的围栏多边形。"""
    return [(float(p["lat"]), float(p["lng"])) for p in cfg["fence"]]


def checkpoints(cfg: dict) -> list[tuple[float, float, int]]:
    return [(float(p["lat"]), float(p["lng"]), int(p.get("pid", 0)))
            for p in cfg["checkpoints"]]


def start_point(cfg: dict) -> tuple[float, float]:
    sp = cfg["start_point"]
    return float(sp["lat"]), float(sp["lng"])


def out_dir(base: str = HERE) -> str:
    d = os.path.join(base, "out")
    os.makedirs(d, exist_ok=True)
    return d
