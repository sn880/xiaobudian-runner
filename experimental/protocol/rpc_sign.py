# -*- coding: utf-8 -*-
"""
通过 Frida RPC 直接调用 App 自己的签名函数 —— 完全不还原算法，黑盒复用。

前提：从 smali / jadx 里找到签名类与方法的全名（hook_sign.js 的日志会打出来）。
     例如 com.xiaobudian.util.SignUtil.getSign(String) -> String

用法:
    python rpc_sign.py --pkg <PACKAGE> --cls com.xiaobudian.util.SignUtil --m getSign --arg "a=1&b=2"
"""
import argparse, sys, time, json

JS_TPL = r"""
Java.perform(function () {
    var CLS = "%(cls)s", M = "%(m)s";
    var C = Java.use(CLS);
    var found = false;
    C.class.getDeclaredMethods().forEach(function (mm) {
        if (mm.getName() !== M) return;
        mm.setAccessible(true);
        var types = mm.getParameterTypes();
        if (types.length === 1 && types[0].getName() === "java.lang.String") {
            found = true;
            rpc.exports.sign = function (s) {
                var r = C[M](s);
                if (r === null) return null;
                if (typeof r === "string") return r;
                return r.toString();
            };
        }
    });
    if (!found) { rpc.exports.sign = function () { return "ERR: no sign(String) on " + CLS; }; }
});
"""


def get_java_argtypes(dev, cls, m):
    """列出候选签名（可选，帮助确认参数类型）"""
    js = """
    Java.perform(function(){ try{
      var C = Java.use("%s");
      rpc.exports.list = function(){
        var out = [];
        C.class.getDeclaredMethods().forEach(function(mm){
          if (mm.getName() !== "%s") return;
          var t = []; mm.getParameterTypes().forEach(function(p){ t.push(p.getName()); });
          out.push(mm.getName()+"("+t.join(",")+")");
        });
        return out;
      };
    }catch(e){ rpc.exports.list = function(){ return ["ERR "+e]; }; } });
    """ % (cls, m)
    s = dev.attach_script(js)
    s.load()
    time.sleep(0.3)
    return s.exports_sync.list()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pkg", required=True)
    ap.add_argument("--cls", required=True)
    ap.add_argument("--m", default="getSign")
    ap.add_argument("--arg", default='{"a":1}')
    ap.add_argument("-U", action="store_true", default=True)
    a = ap.parse_args()

    import frida
    dev = frida.get_usb_device(timeout=10)
    pid = dev.get_frontmost_application().pid if dev.get_frontmost_application() else None
    if pid is None:
        sys.exit("App 未在前台，先手动打开")
    session = dev.attach(pid)
    script = session.create_script(JS_TPL % {"cls": a.cls, "m": a.m})
    script.load()
    out = script.exports_sync.sign(a.arg)
    print(f"[+] {a.cls}.{a.m}({a.arg}) => {out}")
    # 顺带打印所有同名重载，方便确认该用哪个
    try:
        print("[i] overloads:", get_java_argtypes(dev, a.cls, a.m))
    except Exception as e:
        print("[i] overloads 查询跳过:", e)


if __name__ == "__main__":
    main()
