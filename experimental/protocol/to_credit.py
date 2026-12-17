# -*- coding: utf-8 -*-
"""
把「休闲跑」的真实轨迹，改写成「学分跑」的上传报文。

核心思路：不要去猜学分跑接口，而是抓一份**学分跑自己的真实报文**当模板
（在 App 里用学分跑模式开始→跑 50m→结束，让它上传一次，报文结构就全拿到了），
然后把里面跟"跑了多远/多久/什么轨迹"有关的字段，换成休闲跑的真实数据。
课程/学期/打卡点/类型这些"身份字段"一个字都不动 —— 服务端认的就是它们。

用法:
    python to_credit.py --template captures/credit.json --track track_real.json -o credit_upload.json
    python to_credit.py --template ... --track ... --dry

模板可以从 mitm_dump.py 的 captures/*.json 里取：其中 url 含 credit/score/course/
curriculum/valid 的那条（也可以 --list 让脚本自己挑）。
"""
import json, argparse, sys, glob, os, re, time

# 换成"真正表示运动量"的字段名（抓包后按实际改；脚本会尽力自动识别）
METRIC_KEYS = {
    "distance": ["distance", "dist", "mileage", "totalDistance", "runDistance"],
    "duration": ["duration", "time", "usedTime", "totalTime", "costTime", "runTime"],
    "steps": ["steps", "step", "stepCount", "totalSteps"],
    "calorie": ["calorie", "calories", "kcal", "consume"],
    "start": ["startTime", "beginTime", "start_time"],
    "end": ["endTime", "finishTime", "stopTime"],
    "points": ["points", "trackList", "runPoints", "pointList", "locus", "track"],
    "pace": ["pace", "avgPace", "speed"],
}

CREDIT_HINT = re.compile(r"credit|score|course|curriculum|valid|grade|xuefen|sunrun|阳光", re.I)
RUN_HINT = re.compile(r"run|sport|record|track", re.I)


def pick_template(captures_dir):
    """在 captures 里找最像"学分跑上传"的一条"""
    cand = []
    for f in glob.glob(os.path.join(captures_dir, "*.json")):
        try:
            rec = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        url = rec.get("url", "")
        body = rec.get("body") or ""
        score = (2 if CREDIT_HINT.search(url) else 0) + (1 if RUN_HINT.search(url) else 0) \
                + (1 if '"points"' in body or "points" in body else 0) \
                + (1 if rec.get("method") == "POST" else 0)
        if score >= 3:
            cand.append((score, f, url))
    cand.sort(reverse=True)
    return cand


def find_key(obj, aliases, path=""):
    """在嵌套 dict 里找第一个匹配别名的键，返回 (路径列表, 值)"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in aliases:
                return [p for p in path.split("/") if p] + [k], v
        for k, v in obj.items():
            r = find_key(v, aliases, path + "/" + k)
            if r:
                return r
    return None


def set_path(obj, path, value):
    cur = obj
    for p in path[:-1]:
        cur = cur[p]
    cur[path[-1]] = value


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--template", help="学分跑上传报文（captures/*.json）")
    ap.add_argument("--track", default="track_real.json")
    ap.add_argument("--captures", default="captures")
    ap.add_argument("--list", action="store_true", help="只列出候选模板")
    ap.add_argument("-o", "--out", default="credit_upload.json")
    ap.add_argument("--shift-to-now", action="store_true", help="把时间平移到刚刚（多数服务端校验时效）")
    a = ap.parse_args()

    if a.list or not a.template:
        cand = pick_template(a.captures)
        if not cand:
            print("[!] captures/ 里没有像「学分跑上传」的请求。先抓一次学分跑（开始→50m→结束）")
            return
        print("[i] 候选模板（分数, 文件, url）:")
        for s, f, u in cand[:10]:
            print(f"   {s}  {f}\n       {u}")
        print("\n挑一个： python to_credit.py --template <文件> --track track_real.json")
        return

    rec = json.load(open(a.template, encoding="utf-8"))
    body = rec.get("body")
    if not body:
        sys.exit("模板里没有 body，可能抓到的是 GET 响应；换一条 POST")
    try:
        payload = json.loads(body)
    except Exception:
        sys.exit("body 不是纯 JSON（可能加密/表单）。这种情况要在 Frida 层改参数，见 README 路线 D")

    track = json.load(open(a.track, encoding="utf-8"))
    s = track["summary"]

    # 用模板自己的 start/end 差值当尺子，判断 duration 是秒还是毫秒
    dur_scale = 1
    _sh = find_key(payload, set(METRIC_KEYS["start"]))
    _eh = find_key(payload, set(METRIC_KEYS["end"]))
    _dh = find_key(payload, set(METRIC_KEYS["duration"]))
    if _sh and _eh and _dh and isinstance(_sh[1], (int, float)) and isinstance(_eh[1], (int, float)):
        span = abs(_eh[1] - _sh[1])
        if span and abs(span - _dh[1]) < abs(span / 1000.0 - _dh[1]):
            dur_scale = 1000
    print(f"[i] 时长单位推断: {'毫秒' if dur_scale == 1000 else '秒'}")

    changed = {}
    for field, aliases in METRIC_KEYS.items():
        hit = find_key(payload, set(aliases))
        if not hit:
            continue
        path, old = hit
        if field == "distance":
            new = s["distance"]
        elif field == "duration":
            new = int(s["duration"] * dur_scale)
        elif field == "steps":
            new = s.get("steps") or int(s["duration"] * 176 / 60)
        elif field == "calorie":
            new = int(s["distance"] / 1000 * 62 * 1.036)
        elif field == "start":
            new = s["startTime"]
        elif field == "end":
            new = s["endTime"]
        elif field == "points":
            new = [{"lat": p["lat"], "lng": p["lng"], "time": p["ts"]} for p in track["points"]]
        elif field == "pace":
            new = round(s["duration"] / (s["distance"] / 1000), 1) if s["distance"] else 0
        else:
            continue
        set_path(payload, path, new)
        changed["/".join(path)] = (old if not isinstance(old, (list, dict)) else f"<{type(old).__name__} {len(old)}>", new if not isinstance(new, list) else f"<{len(new)} pts>")

    if a.shift_to_now:
        for field in ("start", "end"):
            hit = find_key(payload, set(METRIC_KEYS[field]))
            if hit:
                path, old = hit
                set_path(payload, path, int(time.time() * 1000))

    print("[i] 改动字段:")
    for k, (o, n) in changed.items():
        print(f"   {k}: {o}  ->  {n}")
    if not changed:
        print("[!] 一个字段都没匹配上：把模板 body 贴给我，我按实际字段名改 METRIC_KEYS")

    json.dump(payload, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"[+] 写出 {a.out}")
    print("[!] 还差一步：sign。用 rpc_sign.py 让 App 自己签（推荐），")
    print("    或在 upload.py 里把 URL/header 换成这条模板的、body 换成这里的 payload 再重签。")


if __name__ == "__main__":
    main()
