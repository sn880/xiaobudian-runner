#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
xbd_runner.py —— 校园跑「虚拟定位 + 虚拟步频 + 模拟跑步数据」生成器  v2

设计目标
  1. 生成的轨迹在几何上真的在跑道上、在合法配速区间内
  2. 上报距离 == 用坐标逐点重算的距离（服务端二次核算不会对不上）
  3. 步频/步数/步幅三者自洽（步数 = 距离 / 步幅，步频 = 速度 / 步幅）
  4. 输出三种格式：本项目 JSON、GPX、小步点风格 allLocJson

子命令
  gen    生成轨迹
  show   摘要 + 自检（距离自洽、配速区间、步频自洽、围栏）
  plot   画轨迹预览图
  export 导出 GPX / 小步点风格 JSON / 秒级速度与步频段
  play   按真实时间回放到设备（后端 see play_backend.py）

用法
  python xbd_runner.py gen --dist 2400 --pace 360 --spm 175 -o out/track.json
  python xbd_runner.py show -i out/track.json
  python xbd_runner.py plot -i out/track.json -o out/preview.png
  python xbd_runner.py export -i out/track.json --gpx out/track.gpx --xbd out/xbd.json
  python xbd_runner.py play -i out/track.json --device 127.0.0.1:16384
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

# 虚构示例打卡点（占位坐标，不对应任何真实校区）；请从自己设备的 mmkv 读取真实数据
DONG_TIANJING = [
    (30.000480, 120.000284, 10001),
    (29.999916, 120.000339, 10002),
    (30.000381, 120.000018, 10003),
    (29.999755, 119.999615, 10004),
    (30.000381, 119.999837, 10005),
]
DEFAULT_CENTER = (30.000000, 120.000000)  # 示例中心

TZ = timezone(timedelta(hours=8))
M_PER_DEG_LAT = 111320.0

# 合法配速区间（秒/公里）：3'00" ~ 9'00"
PACE_MIN, PACE_MAX = 180.0, 540.0


# ============================================================ 几何
def m_per_deg_lng(lat: float) -> float:
    return 111320.0 * math.cos(math.radians(lat))


def haversine(a, b) -> float:
    lat1, lng1 = a
    lat2, lng2 = b
    r = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(h)))


def bearing(a, b) -> float:
    lat1, lng1 = math.radians(a[0]), math.radians(a[1])
    lat2, lng2 = math.radians(b[0]), math.radians(b[1])
    dl = lng2 - lng1
    y = math.sin(dl) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def offset(lat, lng, dx_m, dy_m):
    return (lat + dy_m / M_PER_DEG_LAT, lng + dx_m / m_per_deg_lng(lat))


# ============================================================ 形状
class Shape:
    @property
    def length(self):
        raise NotImplementedError

    def point_at(self, s):
        raise NotImplementedError


class TrackShape(Shape):
    """标准 400m 跑道：下直道 → 右半圆 → 上直道 → 左半圆（逆时针）"""

    def __init__(self, lane=2, straight=84.39, radius0=36.5, lane_width=1.22):
        self.r = radius0 + (lane - 1) * lane_width
        self.straight = straight
        self.lap = 2 * straight + 2 * math.pi * self.r

    @property
    def length(self):
        return self.lap

    def point_at(self, s):
        s %= self.lap
        r, L = self.r, self.straight
        if s < L:
            return (-L / 2 + s, -r)
        s -= L
        if s < math.pi * r:
            a = s / r
            return (L / 2 + r * math.sin(a), -r * math.cos(a))
        s -= math.pi * r
        if s < L:
            return (L / 2 - s, r)
        s -= L
        a = s / r
        return (-L / 2 - r * math.sin(a), r * math.cos(a))


class OvalShape(Shape):
    def __init__(self, a, b):
        self.a, self.b = a, b
        n = 2048
        self._n = n
        self._tab = [0.0]
        prev = self._raw(0.0)
        for i in range(1, n + 1):
            p = self._raw(2 * math.pi * i / n)
            self._tab.append(self._tab[-1] + math.dist(prev, p))
            prev = p
        self._len = self._tab[-1]

    def _raw(self, t):
        return (self.a * math.cos(t), self.b * math.sin(t))

    @property
    def length(self):
        return self._len

    def point_at(self, s):
        s %= self._len
        lo, hi = 0, self._n
        while lo < hi:
            mid = (lo + hi) // 2
            if self._tab[mid] < s:
                lo = mid + 1
            else:
                hi = mid
        i = max(1, lo)
        seg = (self._tab[i] - self._tab[i - 1]) or 1e-9
        frac = (s - self._tab[i - 1]) / seg
        return self._raw(2 * math.pi * (i - 1 + frac) / self._n)


class PolyShape(Shape):
    def __init__(self, pts):
        self.pts = list(pts)
        self.seg = [math.dist(a, b) for a, b in zip(self.pts, self.pts[1:])]
        self._len = sum(self.seg)

    @property
    def length(self):
        return self._len

    def point_at(self, s):
        s %= self._len
        for i, d in enumerate(self.seg):
            if s <= d:
                f = s / d if d else 0
                return (self.pts[i][0] + (self.pts[i + 1][0] - self.pts[i][0]) * f,
                        self.pts[i][1] + (self.pts[i + 1][1] - self.pts[i][1]) * f)
            s -= d
        return self.pts[-1]


# ============================================================ 模型
@dataclass
class Point:
    ts: int
    lat: float
    lng: float
    speed: float
    bearing: float
    accuracy: float
    altitude: float
    steps: int
    step_freq: float
    distance: float          # 用 haversine 逐点累加得到（与坐标严丝合缝）


@dataclass
class Track:
    meta: dict = field(default_factory=dict)
    points: list = field(default_factory=list)
    secs: list = field(default_factory=list)   # 秒级 {beginTime,endTime,distance,stepsNum}

    @property
    def distance(self):
        return self.points[-1].distance if self.points else 0.0

    @property
    def duration(self):
        return (self.points[-1].ts - self.points[0].ts) / 1000.0 if len(self.points) > 1 else 0.0

    def to_dict(self):
        return {
            "meta": self.meta,
            "summary": {
                "distance": round(self.distance, 1),
                "duration": int(round(self.duration)),
                "pace": round(self.duration / (self.distance / 1000.0), 1) if self.distance else 0,
                "avg_speed": round(self.distance / self.duration, 3) if self.duration else 0,
                "steps": self.points[-1].steps if self.points else 0,
                "point_count": len(self.points),
            },
            "points": [{
                "ts": p.ts, "lat": round(p.lat, 6), "lng": round(p.lng, 6),
                "speed": round(p.speed, 2), "bearing": round(p.bearing, 1),
                "accuracy": round(p.accuracy, 2), "altitude": round(p.altitude, 1),
                "steps": p.steps, "step_freq": round(p.step_freq, 1),
                "distance": round(p.distance, 2),
            } for p in self.points],
            "secs": self.secs,
        }

    @classmethod
    def from_dict(cls, d):
        t = cls(meta=d.get("meta", {}), secs=d.get("secs", []))
        for p in d["points"]:
            t.points.append(Point(
                ts=p["ts"], lat=p["lat"], lng=p["lng"], speed=p["speed"],
                bearing=p.get("bearing", 0.0), accuracy=p.get("accuracy", 5.0),
                altitude=p.get("altitude", 20.0), steps=p.get("steps", 0),
                step_freq=p.get("step_freq", 0.0), distance=p.get("distance", 0.0)))
        return t


# ============================================================ 配速曲线
def build_speed_profile(dist_target: float, pace_s_per_km: float, seed: int):
    """
    返回 v(d) —— d 为路径弧长（米），返回 m/s。
    形状：3m 内起步加速到 0.92，之后平滑随机游走 ±6%，
          最后 12m 由 1.0 降到 0.80（不是 0.55，避免出现 20'/km 的离群值）。
    """
    rnd = random.Random(seed)
    v0 = 1000.0 / pace_s_per_km

    n = max(6, int(dist_target // 80))
    knots = [1.0]
    for _ in range(n):
        knots.append(max(0.94, min(1.06, knots[-1] + rnd.gauss(0, 0.010))))
    knots.append(1.0)

    def factor(d):
        # 起步：8 米内 0.72 → 0.97（真实跑者两三步就起来了，不能出现 10'/km 以上的离群）
        if d < 8.0:
            return 0.72 + 0.25 * (d / 8.0)
        # 收尾：15 米内 1.00 → 0.84
        if d > dist_target - 15.0:
            k = max(0.0, (dist_target - d) / 15.0)
            return 0.84 + 0.16 * k
        idx = d / dist_target * (len(knots) - 1)
        i = int(idx)
        f = idx - i
        if i >= len(knots) - 1:
            return knots[-1]
        return knots[i] * (1 - f) + knots[i + 1] * f

    return lambda d: max(1.35, v0 * factor(d))   # 下限 1.35 m/s ≈ 12'20"/km


# ============================================================ 核心生成
def _gen_once(dist_target, pace, spm, shape, center, lane, oval_ab, start_ms,
              seed, sample_m, gps_noise, alt_base, rot_deg=90.0):
    rnd = random.Random(seed)
    if shape == "track":
        sh = TrackShape(lane=lane)
    elif shape == "oval":
        sh = OvalShape(*oval_ab)
    else:
        sh = PolyShape([(0, 0), (250, 0), (250, 200), (-50, 200), (-50, -100)])

    v_at = build_speed_profile(dist_target, pace, seed)

    # 步幅：用目标配速 + 目标步频反推（保证步频/步幅/速度三者自洽）
    v_target = 1000.0 / pace
    step_len = v_target / (spm / 60.0)

    pts: list[Point] = []
    s_path = rnd.uniform(0, sh.length * 0.01)
    travelled_hav = 0.0
    arc = 0.0
    t = 0.0
    prev_lat = prev_lng = None

    while arc < dist_target:
        v = v_at(arc)
        dt = max(0.7, min(sample_m / v, 3.0))     # 每步 0.7~3.0 s
        ds = v * dt
        arc += ds
        s_path += ds

        x, y = sh.point_at(s_path)
        # 旋转：让跑道长轴对齐南北（本场地打卡点南北 166m / 东西 93m）
        if rot_deg:
            a = math.radians(rot_deg)
            ca, sa = math.cos(a), math.sin(a)
            x, y = x * ca - y * sa, x * sa + y * ca
        lat, lng = offset(center[0], center[1], x, y)

        # GPS 抖动
        lat += rnd.gauss(0, gps_noise / M_PER_DEG_LAT)
        lng += rnd.gauss(0, gps_noise / m_per_deg_lng(lat))

        if prev_lat is not None:
            travelled_hav += haversine((prev_lat, prev_lng), (lat, lng))
        prev_lat, prev_lng = lat, lng

        t += dt
        # 步数 = 累计 haversine 距离 / 步幅（抖动让步数增长自然）
        steps = int(travelled_hav / step_len)
        inst_spm = spm + rnd.gauss(0, 1.6) + 2.5 * math.sin(travelled_hav / 130.0)

        acc = max(2.5, min(8.0, rnd.gauss(4.6, 0.8)))
        alt = alt_base + 2.5 * math.sin(travelled_hav / 380.0) + rnd.gauss(0, 0.35)

        pts.append(Point(
            ts=start_ms + int(t * 1000),
            lat=lat, lng=lng, speed=v,
            bearing=bearing((prev_lat, prev_lng), (lat, lng)) if len(pts) else 0.0,
            accuracy=acc, altitude=alt,
            steps=steps, step_freq=inst_spm,
            distance=travelled_hav))

    if pts:
        pts[-1].speed = 0.0

    trk = Track()
    trk.points = pts
    trk.meta = {
        "generator": "xbd_runner.py v2",
        "shape": shape,
        "center": {"lat": center[0], "lng": center[1]},
        "lane": lane if shape == "track" else None,
        "step_length_m": round(step_len, 3),
        "arc_length": round(arc, 1),
        "haversine_length": round(travelled_hav, 1),
    }
    return trk


def build_secs(trk: Track):
    """把逐点数据切成 1 秒一段：速度段 + 步频段（对齐真实记录的 speedJson/stepFreqJson 语义）"""
    if len(trk.points) < 2:
        return []
    t0 = trk.points[0].ts
    secs = []
    for sec in range(int((trk.points[-1].ts - t0) / 1000) + 1):
        lo = t0 + sec * 1000
        hi = lo + 1000
        in_win = [p for p in trk.points if lo <= p.ts < hi]
        if not in_win:
            secs.append({"beginTime": lo, "endTime": hi, "distance": 0.0, "stepsNum": 0,
                         "pace": 0.0})
            continue
        d = in_win[-1].distance - (in_win[0].distance - in_win[0].speed)
        d = max(0.0, d)
        steps = sum(1 for p in in_win)  # 段内步数近似
        secs.append({
            "beginTime": lo, "endTime": hi,
            "distance": round(d, 2),
            "stepsNum": int(in_win[-1].step_freq / 60.0 * 1.0 + 0.5),
            "pace": round(1000.0 / (d / 1.0), 1) if d > 0.1 else 0.0,
        })
    trk.secs = secs


def generate(dist=2400.0, pace=360.0, spm=175.0, shape="track",
             center=DEFAULT_CENTER, lane=2, oval=(95.0, 62.0),
             start=None, seed=7, sample_m=10.0, gps_noise=0.8,
             alt_base=22.0, calibrate=True):
    """
    迭代校准两层：
      1) 让 haversine 累计距离 ≈ 目标距离（GPS 噪声会天然放大 1~2%）
      2) 让总时长 / 重算距离 ≈ 目标配速
    """
    if start is None:
        start = datetime.now(TZ).replace(microsecond=0)
    start_ms = int(start.timestamp() * 1000)

    dist_adj = dist
    pace_adj = pace
    trk = None
    for it in range(10):
        trk = _gen_once(dist_adj, pace_adj, spm, shape, center, lane, oval,
                        start_ms, seed, sample_m, gps_noise, alt_base)
        got = trk.distance
        if not calibrate or got <= 0:
            break
        d_err = got / dist
        act_pace = trk.duration / (got / 1000.0) if got else pace
        p_err = act_pace / pace
        if abs(d_err - 1) < 0.002 and abs(p_err - 1) < 0.002:
            break
        # 跑多了就缩目标，跑快了就放慢 —— 都是反向修正
        dist_adj *= dist / got
        pace_adj *= pace / act_pace

    # 把开始时间往前推，使"现在"刚好是跑完的时刻（更像刚刚跑完）
    if trk and trk.points:
        dur_ms = trk.points[-1].ts - trk.points[0].ts
        want_start = start_ms - dur_ms
        for p in trk.points:
            p.ts -= dur_ms

    build_secs(trk)

    dur = trk.duration
    trk.meta.update({
        "duration_s": round(dur, 1),
        "distance_m": round(trk.distance, 1),
        "avg_pace_s_per_km": round(dur / (trk.distance / 1000.0), 1),
        "steps_total": trk.points[-1].steps if trk.points else 0,
        "avg_spm": round((trk.points[-1].steps if trk.points else 0) / (dur / 60.0), 1) if dur else 0,
        "start": datetime.fromtimestamp(trk.points[0].ts / 1000, TZ).strftime("%Y-%m-%d %H:%M:%S"),
        "end": datetime.fromtimestamp(trk.points[-1].ts / 1000, TZ).strftime("%Y-%m-%d %H:%M:%S"),
        "point_count": len(trk.points),
    })
    return trk


# ============================================================ 自检
def audit(trk: Track) -> bool:
    ok = True
    s = trk.to_dict()["summary"]

    # 1) 距离自洽（用落盘坐标重算，和上报值比）
    d = 0.0
    for a, b in zip(trk.points, trk.points[1:]):
        d += haversine((a.lat, a.lng), (b.lat, b.lng))
    dev = abs(d - s["distance"]) / max(s["distance"], 1) * 100
    flag = "OK " if dev < 0.15 else "BAD"
    if dev >= 0.15:
        ok = False
    print(f"[{flag}] 距离自洽   坐标重算 {d:.1f} m vs 上报 {s['distance']:.1f} m  偏差 {dev:.3f}%")

    # 2) 配速区间
    paces = [1000.0 / p.speed for p in trk.points if p.speed > 0.3]
    if paces:
        lo, hi = min(paces), max(paces)
        avg = s["pace"]
        good = PACE_MIN <= lo and hi <= PACE_MAX
        print(f"[{'OK ' if good else 'BAD'}] 配速区间   瞬时 {lo:.0f}~{hi:.0f} s/km "
              f"({lo/60:.2f}'~{hi/60:.2f}')  平均 {avg:.0f} s/km ({avg/60:.2f}')")
        if not good:
            ok = False

    # 3) 步频/步幅自洽
    if trk.points:
        steps = trk.points[-1].steps
        step_len = s["distance"] / steps if steps else 0
        spm = steps / (s["duration"] / 60.0) if s["duration"] else 0
        good = 1.0 <= spm <= 200 and 0.6 <= step_len <= 1.6
        print(f"[{'OK ' if good else 'BAD'}] 步频自洽   总步数 {steps}  平均步频 {spm:.1f} spm  "
              f"步幅 {step_len:.2f} m")
        if not good:
            ok = False

    # 4) 场地围栏
    if trk.points:
        best = min(haversine((p.lat, p.lng), (la, ln)) for p in trk.points for la, ln, _ in DONG_TIANJING)
        lats = [p.lat for p in trk.points]
        lngs = [p.lng for p in trk.points]
        print(f"[{'OK ' if best < 120 else 'WARN'}] 场地围栏   距最近打卡点 {best:.1f} m  "
              f"bbox {min(lats):.6f}~{max(lats):.6f} / {min(lngs):.6f}~{max(lngs):.6f}")

    # 5) 速度突变（相邻点跳变；末点归零是正常收尾，排除）
    core = trk.points[:-1] if len(trk.points) > 2 else trk.points
    jumps = [abs(b.speed - a.speed) for a, b in zip(core, core[1:])]
    if jumps:
        mx = max(jumps)
        print(f"[{'OK ' if mx < 0.8 else 'WARN'}] 速度平滑   相邻点最大跳变 {mx:.2f} m/s")

    print(f"[--] 采样        {len(trk.points)} 点 / {trk.distance:.0f} m  "
          f"= {trk.distance/max(len(trk.points)-1,1):.1f} m/点")
    return ok


def show(trk: Track):
    s = trk.to_dict()["summary"]
    m = trk.meta
    print("=" * 68)
    print(f"距离 {s['distance']/1000:.3f} km    时长 "
          f"{int(s['duration'])//60}:{int(s['duration'])%60:02d}    "
          f"配速 {int(s['pace'])//60}'{int(s['pace'])%60:02d}\"/km")
    print(f"步数 {s['steps']}   平均步频 {m.get('avg_spm')} spm   "
          f"步幅 {m.get('step_length_m')} m")
    print(f"时间 {m.get('start')} → {m.get('end')}")
    print("-" * 68)
    return audit(trk)


# ============================================================ 导出
def export_gpx(trk: Track, path: str):
    body = []
    for p in trk.points:
        dt = datetime.fromtimestamp(p.ts / 1000, TZ).isoformat()
        body.append(
            f'      <trkpt lat="{p.lat:.6f}" lon="{p.lng:.6f}">'
            f'<ele>{p.altitude:.1f}</ele><time>{dt}</time>'
            f'<extensions><speed>{p.speed:.2f}</speed>'
            f'<course>{p.bearing:.1f}</course></extensions></trkpt>')
    with open(path, "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n'
                '<gpx version="1.1" creator="xbd_runner" '
                'xmlns="http://www.topografix.com/GPX/1/1">\n'
                '  <trk><name>run</name><trkseg>\n' + "\n".join(body) +
                "\n  </trkseg></trk>\n</gpx>\n")


def export_xbd(trk: Track, path: str):
    """小步点 runData.allLocJson 风格（字段按真实记录对拍）"""
    t0 = trk.points[0].ts
    locs = []
    for i, p in enumerate(trk.points):
        dt = datetime.fromtimestamp(p.ts / 1000, TZ)
        total_t = max(1, int((p.ts - t0) / 1000))
        locs.append({
            "avgSpeed": round(p.distance / total_t, 2),
            "bdA": round(p.accuracy + 14, 2),
            "bdD": round(p.distance * 0.21, 2),
            "bdG": 1,
            "bdS": round(p.speed, 2),
            "coorType": "GCJ02",
            "count": p.steps,
            "flag": p.ts - (p.ts % 1000),
            "gLat": round(p.lat, 6),
            "gLng": round(p.lng, 6),
            "gainTime": dt.strftime("%Y-%m-%d %H:%M:%S"),
            "id": 5000 + i,
            "lat": round(p.lat, 6),
            "lng": round(p.lng, 6),
            "locType": 1,
            "radius": round(p.accuracy, 2),
            "speed": round(p.speed, 2),
            "state": 1,
            "stepDistance": round(p.distance, 2),
            "totalDis": round(p.distance, 2),
            "totalTime": total_t,
            "type": 0,
            "validDis": round(p.distance, 2),
            "validTime": total_t,
        })

    speed_json = [{
        "beginTime": s["beginTime"], "endTime": s["endTime"],
        "distance": s["distance"], "flag": s["beginTime"], "id": 4700 + i,
    } for i, s in enumerate(trk.secs)]

    step_json = [{
        "avgDiff": 0.0,
        "beginTime": s["beginTime"], "endTime": s["endTime"],
        "flag": s["beginTime"], "id": 4700 + i,
        "maxDiff": 0.0, "minDiff": 1000.0,
        "stepsNum": s["stepsNum"],
    } for i, s in enumerate(trk.secs)]

    out = {
        "rrid": "",
        "uid": "",
        "uuid": "",
        "runData": json.dumps({"allLocJson": json.dumps(locs, ensure_ascii=False),
                               "useZip": False}, ensure_ascii=False),
        "fixedPointJson": json.dumps({"fivePointJson": "[]", "useZip": False}),
        "speedJson": json.dumps(speed_json, ensure_ascii=False),
        "stepFreqJson": json.dumps(step_json, ensure_ascii=False),
        "_note": "模拟数据：轨迹+步频由 xbd_runner.py 生成，不含任何签名",
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)


def plot(trk: Track, path: str):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        print("需要 pillow: pip install pillow")
        return

    W, H, PAD = 900, 900, 60
    img = Image.new("RGB", (W, H), (16, 20, 28))
    dr = ImageDraw.Draw(img)

    lats = [p.lat for p in trk.points]
    lngs = [p.lng for p in trk.points]
    lat0, lat1 = min(lats), max(lats)
    lng0, lng1 = min(lngs), max(lngs)
    sy = (H - 2 * PAD) / max(lat1 - lat0, 1e-9)
    sx = (W - 2 * PAD) / max(lng1 - lng0, 1e-9)
    sc = min(sx, sy)

    def tx(lat, lng):
        return (PAD + (lng - lng0) * sc, H - PAD - (lat - lat0) * sc)

    # 打卡点
    for la, ln, pid in DONG_TIANJING:
        x, y = tx(la, ln)
        dr.ellipse([x - 6, y - 6, x + 6, y + 6], outline=(255, 90, 90), width=2)
        dr.text((x + 9, y - 6), str(pid), fill=(255, 120, 120))

    # 轨迹，按速度着色
    vmax = max((p.speed for p in trk.points), default=1) or 1
    for a, b in zip(trk.points, trk.points[1:]):
        t = min(1.0, a.speed / vmax)
        col = (int(60 + 195 * t), int(220 - 140 * t), 90)
        dr.line([tx(a.lat, a.lng), tx(b.lat, b.lng)], fill=col, width=3)

    x, y = tx(trk.points[0].lat, trk.points[0].lng)
    dr.ellipse([x - 8, y - 8, x + 8, y + 8], fill=(80, 220, 120))
    dr.text((PAD, 18),
            f"{trk.distance/1000:.2f} km  {int(trk.duration)//60}:{int(trk.duration)%60:02d}  "
            f"{trk.meta.get('avg_pace_s_per_km',0)/60:.2f}'/km  {len(trk.points)} pts",
            fill=(220, 230, 240))
    img.save(path)
    print("preview ->", path)


# ============================================================ CLI
def load_track(p):
    with open(p, encoding="utf-8") as f:
        return Track.from_dict(json.load(f))


def main():
    ap = argparse.ArgumentParser(prog="xbd_runner")
    sub = ap.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("gen")
    g.add_argument("--dist", type=float, default=2400)
    g.add_argument("--pace", type=float, default=360)
    g.add_argument("--spm", type=float, default=175)
    g.add_argument("--shape", default="track", choices=["track", "oval", "line"])
    g.add_argument("--lat", type=float, default=DEFAULT_CENTER[0])
    g.add_argument("--lng", type=float, default=DEFAULT_CENTER[1])
    g.add_argument("--lane", type=int, default=2)
    g.add_argument("--oval-a", type=float, default=68.0)
    g.add_argument("--oval-b", type=float, default=33.0)
    g.add_argument("--seed", type=int, default=7)
    g.add_argument("--sample", type=float, default=4.0)
    g.add_argument("--noise", type=float, default=0.8)
    g.add_argument("--start", default=None)
    g.add_argument("--no-calibrate", action="store_true")
    g.add_argument("-o", "--out", default="out/track.json")

    s = sub.add_parser("show")
    s.add_argument("-i", "--input", default="out/track.json")

    pl = sub.add_parser("plot")
    pl.add_argument("-i", "--input", default="out/track.json")
    pl.add_argument("-o", "--out", default="out/preview.png")

    e = sub.add_parser("export")
    e.add_argument("-i", "--input", default="out/track.json")
    e.add_argument("--gpx", default="out/track.gpx")
    e.add_argument("--xbd", default="out/xbd.json")

    p = sub.add_parser("play")
    p.add_argument("-i", "--input", default="out/track.json")
    p.add_argument("--device", default="127.0.0.1:16384")
    p.add_argument("--backend", default="frida", choices=["frida", "adb"])
    p.add_argument("--speed", type=float, default=1.0)
    p.add_argument("--loop", action="store_true")
    p.add_argument("--dry", action="store_true")

    args = ap.parse_args()

    if args.cmd == "gen":
        start = (datetime.strptime(args.start, "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ)
                 if args.start else None)
        trk = generate(dist=args.dist, pace=args.pace, spm=args.spm, shape=args.shape,
                       center=(args.lat, args.lng), lane=args.lane,
                       oval=(args.oval_a, args.oval_b), start=start,
                       seed=args.seed, sample_m=args.sample, gps_noise=args.noise,
                       calibrate=not args.no_calibrate)
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(trk.to_dict(), f, ensure_ascii=False, indent=1)
        print("written", args.out)
        show(trk)

    elif args.cmd == "show":
        show(load_track(args.input))

    elif args.cmd == "plot":
        plot(load_track(args.input), args.out)

    elif args.cmd == "export":
        trk = load_track(args.input)
        if args.gpx:
            os.makedirs(os.path.dirname(args.gpx) or ".", exist_ok=True)
            export_gpx(trk, args.gpx)
            print("gpx  ->", args.gpx)
        if args.xbd:
            os.makedirs(os.path.dirname(args.xbd) or ".", exist_ok=True)
            export_xbd(trk, args.xbd)
            print("xbd  ->", args.xbd)

    elif args.cmd == "play":
        print("play 子命令已移除；请用仓库根目录的 driver_smooth.py 驱动 MuMu 定位。")


if __name__ == "__main__":
    main()
