# -*- coding: utf-8 -*-
"""
mitmproxy 抓包落盘插件 —— 只抓跑步相关请求，连 body 一起存，方便还原 sign。

启动:
    mitmdump -s mitm_dump.py -p 8888 --set block_public=true
    手机 wifi 代理 -> 本机:8888，装 mitm.it 证书（Android 7+ 需 frida 绕过或把证书塞进系统分区）

产物: captures/ 下每个请求一个 json + body.bin
"""
import json, os, re, time
from mitmproxy import http

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "captures")
os.makedirs(OUT, exist_ok=True)
KEYS = re.compile(r"run|sport|track|point|record|pace|distance|step|sign", re.I)


def response(flow: http.HTTPFlow):
    url = flow.request.pretty_url
    body = flow.request.get_text(strict=False) or ""
    if not KEYS.search(url + body):
        return
    stamp = time.strftime("%H%M%S") + f"_{abs(hash(url)) % 10000:04d}"
    rec = {
        "method": flow.request.method,
        "url": url,
        "headers": dict(flow.request.headers),
        "body": body,
        "status": flow.response.status_code if flow.response else None,
        "resp": (flow.response.get_text(strict=False) or "")[:2000] if flow.response else None,
    }
    with open(os.path.join(OUT, stamp + ".json"), "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
    print(f"[dump] {flow.request.method} {url} -> {stamp}.json")


def request(flow: http.HTTPFlow):
    pass
