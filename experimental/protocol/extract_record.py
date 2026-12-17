# -*- coding: utf-8 -*-
"""
从 captures/*.json 里把"真实跑步记录"抽出来 —— 休闲跑跑完的那条轨迹。
兼容常见结构：
  - {"points":[{"lat":..,"lng":..,"time"/"ts":..,"speed":..}]}
  - {"trackList":[...]} / {"runPoints":[...]} / {"data":{"list":[...]}}
  - "lat,lng;lat,lng" / "lat,lng|lat,lng" 字符串
输出统一的 track_real.json（与 gen_track.py 同格式，后续脚本都能吃）。

用法:
    python extract_record.py                # 扫 captures/ 全部
    python extract_record.py captures/xxx.json
"""
import json, os, re, sys, glob

FIELDS_LAT = ("lat", "latitude", "y", "la")
FIELDS_LNG = ("lng", "lon", "longitude", "x", "lo")
FIELDS_TS = ("time", "ts", "timestamp", "t", "gpsTime")


def dig_points(obj, depth=0):
    """递归找"看起来像点数组"的东西"""
    if depth > 8:
        return None
    if isinstance(obj, list):
        if len(obj) >= 5 and all(isinstance(x, dict) for x in obj[:5]):
            k = obj[0].keys()
            if any(f in k for f in FIELDS_LAT) and any(f in k for f in FIELDS_LNG):
                return obj
        for x in obj:
            r = dig_points(x, depth + 1)
            if r:
                return r
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, str) and re.match(r"^-?\d+\.\d+,-?\d+\.\d+(;-?\d+\.\d+,-?\d+\.\d+)+", v):
                return v
            r = dig_points(v, depth + 1)
            if r:
                return r
    return None


def norm_points(raw):
    out = []
    if isinstance(raw, str):
        for seg in re.split(r"[;|]", raw.strip()):
            if "," not in seg:
                continue
            a, b = seg.split(",")[:2]
            out.append({"lat": float(a), "lng": float(b), "ts": 0, "speed": 0.0})
        return out
    for p in raw:
        lat = next((p[f] for f in FIELDS_LAT if f in p), None)
        lng = next((p[f] for f in FIELDS_LNG if f in p), None)
        if lat is None or lng is None:
            continue
        ts = next((p[f] for f in FIELDS_TS if f in p), 0)
        sp = next((p[f] for f in ("speed", "v", "velocity", "sp") if f in p), 0.0)
        try:
            out.append({"lat": round(float(lat), 6), "lng": round(float(lng), 6),
                        "ts": int(float(ts)), "speed": round(float(sp or 0), 2)})
        except (TypeError, ValueError):
            continue
    return out


def hav(a, b, c, d):
    import math
    R = 6371008.8
    f1, f2 = math.radians(a), math.radians(c)
    dp, dl = f2 - f1, math.radians(d - b)
    x = math.sin(dp / 2) ** 2 + math.cos(f1) * math.cos(f2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(x))


def summarize(pts):
    dist = sum(hav(pts[i]["lat"], pts[i]["lng"], pts[i + 1]["lat"], pts[i + 1]["lng"])
               for i in range(len(pts) - 1))
    ts = [p["ts"] for p in pts if p["ts"]]
    dur = (max(ts) - min(ts)) / (1000.0 if max(ts) > 1e11 else 1.0) if len(ts) >= 2 else 0
    return dist, dur


def main():
    files = sys.argv[1:] or sorted(glob.glob("captures/*.json"))
    if not files:
        print("[!] 没有抓包文件。先跑 mitmdump -s mitm_dump.py -p 8888，然后在 App 里打开这条记录")
        return
    best = None
    for f in files:
        try:
            rec = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        for key in ("resp", "body"):
            blob = rec.get(key)
            if not blob:
                continue
            try:
                obj = json.loads(blob) if isinstance(blob, str) else blob
            except Exception:
                continue
            raw = dig_points(obj)
            if not raw:
                continue
            pts = norm_points(raw)
            if len(pts) < 10:
                continue
            dist, dur = summarize(pts)
            if best is None or dist > best[0]:
                best = (dist, dur, pts, f)
    if not best:
        print("[!] 没在抓包里找到轨迹点数组。可能：只抓到了列表页（不含 points），需要点进「记录详情」再抓一次；或者 points 是加密/二进制。")
        return
    dist, dur, pts, src = best
    track = {
        "summary": {"distance": round(dist, 1), "duration": int(dur),
                    "pace": round(dur / (dist / 1000.0), 1) if dist else 0,
                    "startTime": pts[0]["ts"], "endTime": pts[-1]["ts"],
                    "pointCount": len(pts), "source": src},
        "points": pts,
    }
    json.dump(track, open("track_real.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"[+] 来源 {src}")
    print(f"[+] {len(pts)} 点  {dist:.1f} m  {dur:.0f} s  配速 "
          f"{int(track['summary']['pace'])//60}'{int(track['summary']['pace'])%60:02d}\"")
    print("[+] 写出 track_real.json")


if __name__ == "__main__":
    main()
