# -*- coding: utf-8 -*-
"""
patch_multihal.py —— 等长替换 HAL 的 DT_NEEDED 库名，把自编库塞进传感器 HAL。

原理
  ELF 的 .dynstr 里存库名；把沒被实际使用的 ``libfmq.so`` 换成 ``libhoo.so``
  （不足的长度用 NUL 补），所有偏移保持不变。动态加载器启动 HAL 时会先加载
  libhoo.so，它的构造函数随即起线程向 HAL 注入传感器事件。

用法（一般由 install_hook.py 调用）
  python patch_multihal.py multihal_orig multihal_patched
  python patch_multihal.py multihal_orig multihal_patched --old libfmq.so --new libhoo.so
"""
from __future__ import annotations

import argparse
import sys


def patch_bytes(data: bytes, old_name: str = "libfmq.so",
                new_name: str = "libhoo.so") -> tuple[bytes, int]:
    """返回 (patched_data, occurrences)。库名等长（NUL 补齐），不移动任何偏移。"""
    old = old_name.encode() + b"\x00"
    new_raw = new_name.encode()
    if len(new_raw) > len(old) - 1:
        raise ValueError("新库名太长: %r（最多 %d 字符）" % (new_name, len(old) - 1))
    new = new_raw + b"\x00" * (len(old) - len(new_raw))
    assert len(old) == len(new)

    n = data.count(old)
    if n == 0:
        raise ValueError("找不到 DT_NEEDED 名 %r，可能已被替换或版本不同" % old_name)
    out = data.replace(old, new)
    return out, n


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("src", help="原始 multihal 可执行文件")
    ap.add_argument("dst", help="输出文件")
    ap.add_argument("--old", default="libfmq.so")
    ap.add_argument("--new", default="libhoo.so")
    args = ap.parse_args(argv)

    with open(args.src, "rb") as f:
        data = f.read()
    try:
        out, n = patch_bytes(data, args.old, args.new)
    except ValueError as e:
        print("失败:", e)
        return 1
    with open(args.dst, "wb") as f:
        f.write(out)

    # 校验
    residual = out.count(args.old.encode() + b"\x00")
    added = out.count(args.new.encode() + b"\x00")
    print("读取 %s: %d bytes" % (args.src, len(data)))
    print("替换 %s -> %s: %d 处" % (args.old, args.new, n))
    print("写出 %s: %d bytes（残留旧名 %d，新增新名 %d）" % (args.dst, len(out), residual, added))
    return 0 if residual == 0 and added > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
