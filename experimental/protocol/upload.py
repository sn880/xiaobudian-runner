# -*- coding: utf-8 -*-
"""
小步点 跑步数据上传器（重放 / 构造上传）
前置：用 hook_sign.js + mitmproxy 抓到一次真实上传，把 URL、header、body 字段抄进下面的 CONFIG。

流程：
  1) 抓包得到 POST 目标、必填 header（token / device-id / timestamp / nonce）
  2) 把 sign 算法还原成 sign()，或者直接用 hook 打出来的 sign 原样复用（时间戳也要一起复现才有效）
  3) python upload.py --track track.json
"""
import json, time, hashlib, hmac, argparse, sys, os, random, string
import urllib.request, urllib.error

# ============ CONFIG：抓包后改这里 ============
BASE = "https://API_HOST"                 # 抓包看到的域名
PATH = "/api/v1/run/record/upload"        # 抓包看到的路径
METHOD = "POST"

HEADERS = {
    "User-Agent": "okhttp/4.9.3",
    "Content-Type": "application/json; charset=utf-8",
    "Accept-Encoding": "gzip",
    # 以下三项从抓包里抄，注意时效
    "token": "TOKEN_FROM_CAPTURE",
    "deviceId": "DEVICE_ID_FROM_CAPTURE",
    "appVersion": "1.0.0",
}

APP_KEY = "APP_KEY_FROM_SMALI"            # 反编译后在 BuildConfig / 常量里找
SIGN_FIELD = "sign"                        # 有的版本叫 signature / s
TS_FIELD = "timestamp"                     # 毫秒或秒，按抓包判断
NONCE_FIELD = "nonce"
# ==============================================


def nonce(n=16):
    return "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(n))


def sign(params: dict, key: str = APP_KEY) -> str:
    """典型签名：参数按 key 字典序拼 k=v&... + key，再 md5 / hmac-sha256。
    抓包比对后改成实际那一种即可。"""
    s = "&".join(f"{k}={params[k]}" for k in sorted(params) if params[k] is not None)
    s = s + key
    return hashlib.md5(s.encode("utf-8")).hexdigest()


def sign_hmac(params: dict, key: str = APP_KEY) -> str:
    s = "&".join(f"{k}={params[k]}" for k in sorted(params) if params[k] is not None)
    return hmac.new(key.encode(), s.encode(), hashlib.sha256).hexdigest()


def build_body(track, ts_ms=None):
    """把生成的轨迹塞进抓包看到的 body 结构里。字段名按实际抓包改。"""
    s = track["summary"]
    ts = ts_ms or int(time.time() * 1000)
    body = {
        "distance": s["distance"],
        "duration": s["duration"],
        "startTime": s["startTime"],
        "endTime": s["endTime"],
        "calorie": s["calorie"],
        "steps": s["steps"],
        "pace": s["pace"],
        "avgSpeed": s["avgSpeed"],
        "points": [{"lat": p["lat"], "lng": p["lng"], "time": p["ts"],
                    "speed": p["speed"]} for p in track["points"]],
        TS_FIELD: ts,
        NONCE_FIELD: nonce(),
    }
    body[SIGN_FIELD] = sign({k: v for k, v in body.items() if k != SIGN_FIELD})
    return body


def upload(body, dry=False):
    data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
    req = urllib.request.Request(BASE + PATH, data=data, headers=HEADERS, method=METHOD)
    print(f"[>] {METHOD} {BASE}{PATH}  {len(data)} bytes")
    if dry:
        print("[dry-run] body head:", data[:400])
        return None
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            txt = r.read().decode("utf-8", "replace")
            print(f"[<] HTTP {r.status}\n{txt[:800]}")
            return txt
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", "replace")
        print(f"[<] HTTP {e.code}\n{txt[:800]}")
        return txt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--track", default="track.json")
    ap.add_argument("--dry", action="store_true", help="只打印不发送")
    a = ap.parse_args()
    if not os.path.exists(a.track):
        sys.exit(f"缺少 {a.track}，先跑 gen_track.py")
    track = json.load(open(a.track, encoding="utf-8"))
    body = build_body(track)
    print("[i] summary:", json.dumps(track["summary"], ensure_ascii=False))
    print("[i] sign =", body[SIGN_FIELD])
    upload(body, dry=a.dry)


if __name__ == "__main__":
    main()
