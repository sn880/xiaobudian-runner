# -*- coding: utf-8 -*-
"""
install_hook.py —— 一次性部署：把步频注入库装进传感器的 HAL 进程。

流程
  1) 从模拟器 pull 出 HAL 主程序与 impl.kona.so
  2) 用 pyelftools 解析 postSensorEvent 偏移与 .data.rel.ro 区间
  3) 用 clang 编译 native/sensor_hook3.c -> libhoo.so（把偏移通过 -D 传入）
  4) 等长替换 HAL 的 DT_NEEDED：libfmq.so -> libhoo.so
  5) 推回设备、备份原 HAL、killall -9 后重启 HAL
  6) 验证 libhoo.so 已加载、dumpsys 里加速度在 6.2~13.4 之间起伏

用法
  python native/install_hook.py                 # 全流程
  python native/install_hook.py --phase check   # 只检查环境
  python native/install_hook.py --phase build   # 只 pull + 编译 + patch（不推回）
  python native/install_hook.py --phase deploy  # 只推回已构建的产物
  python native/install_hook.py --phase restore # 还原原 HAL
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (ROOT, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)

import xbd_config  # noqa: E402
from device import Device  # noqa: E402
from patch_multihal import patch_bytes  # noqa: E402


def analyze_impl(path: str) -> dict:
    """解析 impl 库：返回 e_machine / post_off / vtable_lo / vtable_span / symbol。"""
    try:
        from elftools.elf.elffile import ELFFile
    except ImportError:
        raise SystemExit("缺少 pyelftools：pip install pyelftools")

    with open(path, "rb") as f:
        elf = ELFFile(f)
        machine = elf.header["e_machine"]
        dynsym = elf.get_section_by_name(".dynsym")
        post, sym_name = None, None
        if dynsym is not None:
            for s in dynsym.iter_symbols():
                if "postSensorEvent" in s.name:
                    post, sym_name = s["st_value"], s.name
                    break
        relro = elf.get_section_by_name(".data.rel.ro")
        if post is None:
            raise SystemExit("未在 .dynsym 找到 postSensorEvent 符号")
        if relro is None:
            raise SystemExit("未找到 .data.rel.ro 段")
        vt = int(relro["sh_addr"])
        vt_size = int(relro["sh_size"])
        span = max(0x800, ((vt_size + 0xFF) // 0x100) * 0x100)
        return {"machine": machine, "post_off": int(post),
                "vtable_lo": vt, "vtable_span": span, "symbol": sym_name}


def clang_target(machine: str) -> str:
    if machine == "EM_X86_64":
        return "x86_64-pc-linux-gnu"
    if machine == "EM_AARCH64":
        return "aarch64-linux-gnu"
    raise SystemExit("不支持的架构 %s" % machine)


def build(cfg, device, workdir, clang):
    os.makedirs(workdir, exist_ok=True)
    hal_main = os.path.join(workdir, "multihal_orig")
    impl = os.path.join(workdir, "impl_kona.so")
    patched = os.path.join(workdir, "multihal_patched")
    lib = os.path.join(workdir, "libhoo.so")

    print("[1/4] pull HAL 主程序与实现库")
    if not device.pull(cfg["hal_main"], hal_main):
        raise SystemExit("pull 失败: %s" % cfg["hal_main"])
    if not device.pull(cfg["hal_impl"], impl):
        raise SystemExit("pull 失败: %s" % cfg["hal_impl"])

    print("[2/4] 解析 ELF 偏移")
    info = analyze_impl(impl)
    print("  架构 %s | %s @ 0x%x | .data.rel.ro @ 0x%x (span 0x%x)"
          % (info["machine"], info["symbol"], info["post_off"],
             info["vtable_lo"], info["vtable_span"]))
    target = clang_target(info["machine"])

    print("[3/4] 编译 sensor_hook3.c")
    cmd = [clang, "-target", target, "-O2", "-fPIC", "-shared", "-nostdlib",
           "-fno-stack-protector", "-fno-builtin",
           "-DPOST_OFF=0x%xULL" % info["post_off"],
           "-DVTABLE_LO=0x%xULL" % info["vtable_lo"],
           "-DVTABLE_SPAN=0x%xULL" % info["vtable_span"],
           "-o", lib, os.path.join(HERE, "sensor_hook3.c")]
    print("  " + " ".join(cmd))
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    if r.returncode != 0:
        raise SystemExit("clang 失败:\n" + (r.stderr or r.stdout))

    print("[4/4] 等长替换 DT_NEEDED")
    with open(hal_main, "rb") as f:
        data = f.read()
    out, n = patch_bytes(data, "libfmq.so", "libhoo.so")
    with open(patched, "wb") as f:
        f.write(out)
    print("  替换 %d 处，残留 %d" % (n, out.count(b"libfmq.so\x00")))

    return {"hal_main": hal_main, "impl": impl, "patched": patched, "lib": lib}


def deploy(cfg, device, workdir):
    hal_main = os.path.join(workdir, "multihal_orig")
    patched = os.path.join(workdir, "multihal_patched")
    lib = os.path.join(workdir, "libhoo.so")
    if not all(os.path.exists(p) for p in (hal_main, patched, lib)):
        raise SystemExit("缺少构建产物，先执行 --phase build")

    print("[deploy 1/5] adb root")
    if not device.prepare_root():
        print("  警告: 当前 adbd 不是 root，后续写入可能失败")

    print("[deploy 2/5] 备份原 HAL（只备份一次）")
    device.shell("if [ ! -f %s ]; then cp %s %s; fi"
                 % (cfg["hal_backup"], cfg["hal_main"], cfg["hal_backup"]))

    print("[deploy 3/5] 写入 libhoo.so")
    device.shell("mount -o rw,remount /vendor 2>/dev/null; "
                 "mount -o rw,remount /system/vendor 2>/dev/null; true")
    lib_path = cfg["hal_lib_dir"].rstrip("/") + "/libhoo.so"
    if not device.push(lib, lib_path):
        raise SystemExit("push 失败: %s" % lib_path)
    device.shell("chmod 644 %s" % lib_path)

    print("[deploy 4/5] 写入打过补丁的 HAL")
    tmp = "/data/local/tmp/xbd_multihal_patched"
    if not device.push(patched, tmp):
        raise SystemExit("push 失败: %s" % tmp)
    out = device.shell("cp %s %s && chmod 755 %s && echo OK"
                       % (tmp, cfg["hal_main"], cfg["hal_main"]))
    if "OK" not in out:
        raise SystemExit("替换 HAL 失败（/vendor 可能只读）: %s" % out.strip())

    print("[deploy 5/5] 重启 HAL（必须 killall -9，否则旧进程继续跑）")
    device.shell("stop %s; killall -9 android.hardware.sensors@2.1-service.multihal; "
                 "start %s" % (cfg["hal_service"], cfg["hal_service"]))
    time.sleep(3)
    verify(cfg, device)


def verify(cfg, device):
    pid = device.shell("pidof android.hardware.sensors@2.1-service.multihal").strip()
    print("  HAL pid:", pid or "(未运行)")
    if not pid:
        return
    maps_cnt = device.shell("grep -c libhoo /proc/%s/maps" % pid).strip()
    print("  libhoo 映射段数:", maps_cnt, "(应为 4)")
    out = device.shell("dumpsys sensorservice")
    idx = out.find("Recent Sensor events")
    print("  --- Recent Sensor events ---")
    print("\n".join(out[idx:idx + 1600].splitlines()[:28]) if idx >= 0
          else "  (未找到 Recent Sensor events)")


def restore(cfg, device):
    device.prepare_root()
    out = device.shell("if [ -f %s ]; then cp %s %s && chmod 755 %s && echo OK; fi"
                       % (cfg["hal_backup"], cfg["hal_backup"], cfg["hal_main"], cfg["hal_main"]))
    print("还原 HAL:", "OK" if "OK" in out else "失败（没有备份文件？）")
    device.shell("stop %s; killall -9 android.hardware.sensors@2.1-service.multihal; "
                 "start %s" % (cfg["hal_service"], cfg["hal_service"]))
    print("已重启 HAL。libhoo.so 可留可删：%s/libhoo.so" % cfg["hal_lib_dir"].rstrip("/"))


def main():
    cfg = xbd_config.load()
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=["all", "check", "build", "deploy", "restore"],
                    default="all")
    ap.add_argument("--workdir", default=os.path.join(ROOT, "build"))
    ap.add_argument("--clang", default="clang")
    args = ap.parse_args()

    device = Device(cfg)
    if not device.adb_online():
        raise SystemExit("adb 未连接 %s；先启动 MuMu 并 adb connect" % device.serial)

    if args.phase == "check":
        print("serial:", device.serial, "online:", device.adb_online(),
              "root:", device.prepare_root())
        print("HAL main:", cfg["hal_main"], "exists:",
              "yes" if "No such" not in device.shell("ls %s" % cfg["hal_main"]) else "no")
        print("impl:", cfg["hal_impl"], "exists:",
              "yes" if "No such" not in device.shell("ls %s" % cfg["hal_impl"]) else "no")
        return 0
    if args.phase == "restore":
        restore(cfg, device)
        return 0
    if args.phase in ("build", "all"):
        build(cfg, device, args.workdir, args.clang)
    if args.phase in ("deploy", "all"):
        deploy(cfg, device, args.workdir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
