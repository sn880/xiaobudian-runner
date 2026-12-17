# -*- coding: utf-8 -*-
"""adb / MuMuManager 封装。

所有与模拟器交互的脚本共用这里的 Device 类：
  - adb 命令统一带 -s <serial>
  - MuMuManager 命令统一用 config 里的路径与实例号
  - 输出按 UTF-8 解码，避免中文日志乱码
"""
from __future__ import annotations

import re
import subprocess
import time

import xbd_config


class Device:
    def __init__(self, cfg: dict | None = None):
        self.cfg = cfg or xbd_config.load()
        self.serial = self.cfg["adb_serial"]
        self.mumu_path = self.cfg["mumu_manager"]
        self.instance = str(self.cfg.get("mumu_instance", 0))
        self.package = self.cfg["package"]

    # ---------------- adb ----------------
    def adb(self, *args: str, timeout: float = 20, binary: bool = False):
        """执行 adb -s <serial> <args>，返回 CompletedProcess。"""
        cmd = ["adb", "-s", self.serial, *args]
        if binary:
            return subprocess.run(cmd, capture_output=True, timeout=timeout)
        return subprocess.run(cmd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)

    def shell(self, command: str, timeout: float = 20) -> str:
        try:
            return self.adb("shell", command, timeout=timeout).stdout or ""
        except (subprocess.TimeoutExpired, FileNotFoundError):
            return ""

    def push(self, local: str, remote: str, timeout: float = 30) -> bool:
        r = self.adb("push", local, remote, timeout=timeout)
        return r.returncode == 0

    def pull(self, remote: str, local: str, timeout: float = 60) -> bool:
        r = self.adb("pull", remote, local, timeout=timeout)
        return r.returncode == 0

    def prepare_root(self, wait: float = 1.5) -> bool:
        """adb root（MuMu 默认 adbd 已是 root，失败也不致命）。"""
        try:
            self.adb("root", timeout=10)
        except Exception:
            pass
        time.sleep(wait)
        out = self.shell("id")
        return "uid=0" in out

    def app_uid(self) -> str:
        """取 App 的 uid（Android 10+ 通常是 10042 这类数字）。"""
        out = self.shell(f"stat -c %u /data/data/{self.package}").strip()
        if out.isdigit():
            return out
        m = re.search(r"u(\d+)_a\d+", self.shell(f"dumpsys package {self.package}"))
        return m.group(1) if m else ""

    def app_running(self) -> bool:
        out = self.shell("dumpsys activity activities | grep mResumedActivity")
        return self.package in out

    def start_app(self) -> None:
        self.shell(f"am force-stop {self.package}")
        self.shell(f"am start -n {self.cfg['launch_activity']}")

    # ---------------- MuMu ----------------
    def mumu(self, *args: str, timeout: float = 40):
        cmd = [self.mumu_path, *args]
        return subprocess.run(cmd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)

    def mumu_tool_location(self, lat: float, lng: float) -> None:
        """把 GPS 写进 MuMu 的 HAL 定位（不经过 Android mock provider）。"""
        try:
            self.mumu("control", "-v", self.instance, "tool", "location",
                      "--latitude", "%.7f" % lat,
                      "--longitude", "%.7f" % lng)
        except (subprocess.TimeoutExpired, FileNotFoundError):
            pass

    # ---------------- 定位读数 ----------------
    def read_gps(self) -> tuple[float, float] | None:
        out = self.shell("dumpsys location")
        m = re.search(r"last location=Location\[gps ([\d.\-]+),([\d.\-]+)", out)
        return (float(m.group(1)), float(m.group(2))) if m else None

    # ---------------- 模拟器信息 ----------------
    def mumu_started(self) -> bool:
        try:
            out = self.mumu("info", "-v", self.instance).stdout
        except Exception:
            return False
        return bool(re.search(r'"is_android_started"\s*:\s*true', out))

    def adb_online(self) -> bool:
        try:
            out = subprocess.run(["adb", "devices"], capture_output=True, text=True,
                                 encoding="utf-8", errors="replace", timeout=10).stdout
        except Exception:
            return False
        return bool(re.search(re.escape(self.serial) + r"\s+device", out))
