/*
 * Frida 脚本 —— 小步点 / 同类校园跑 App
 * 目标：1) 干掉 SSL Pinning 让 mitmproxy 看得见明文
 *      2) hook 到"跑步数据上传"请求，打印 URL / header / 明文 body / sign 原文
 *      3) 直接 hook 签名函数，拿到 java 层 sign 的输入输出（用于还原算法）
 *
 * 用法:
 *   frida -U -f com.xiaobudian.student -l hook_sign.js --no-pause
 *   （包名先用 `frida-ps -Uai` 确认真实包名）
 */
Java.perform(function () {
    var TAG = "[XD]";

    /* ---------- 1. 通用 SSL 信任绕过（OkHttp / TrustManager / HostnameVerifier） ---------- */
    try {
        var X509TrustManager = Java.use("javax.net.ssl.X509TrustManager");
        var SSLContext = Java.use("javax.net.ssl.SSLContext");
        var TrustManager = Java.registerClass({
            name: "com.frida.FakeTM",
            implements: [X509TrustManager],
            methods: {
                checkClientTrusted: function () {},
                checkServerTrusted: function () {},
                getAcceptedIssuers: function () { return []; }
            }
        });
        var ctx = SSLContext.getInstance("TLS");
        ctx.init(null, [TrustManager.$new()], null);
        SSLContext.init.overload("[Ljavax.net.ssl.KeyManager;", "[Ljavax.net.ssl.TrustManager;", "java.security.SecureRandom")
            .implementation = function (a, b, c) {
                console.log(TAG + " SSLContext.init -> fake TrustManager");
                this.init(a, [TrustManager.$new()], c);
            };
    } catch (e) { console.log(TAG + " TM hook fail: " + e); }

    try {
        var OkHttpClient = Java.use("okhttp3.OkHttpClient");
        var Builder = Java.use("okhttp3.OkHttpClient$Builder");
        Builder.build.implementation = function () {
            var c = this.build();
            try {
                var HNV = Java.registerClass({
                    name: "com.frida.FakeHNV",
                    implements: [Java.use("javax.net.ssl.HostnameVerifier")],
                    methods: { verify: function (h, s) { return true; } }
                });
                c.hostnameVerifier(HNV.$new());
            } catch (e2) {}
            return c;
        };
    } catch (e) { console.log(TAG + " okhttp hook skip: " + e); }

    /* ---------- 2. 抓所有 OkHttp 请求（含 body + header） ---------- */
    function hookOkHttp(cls) {
        try {
            var C = Java.use(cls);
            C.newCall.overload("okhttp3.Request").implementation = function (req) {
                try {
                    var url = req.url().toString();
                    var method = req.method();
                    var hdr = req.headers().toString();
                    var body = "";
                    var rb = req.body();
                    if (rb !== null) {
                        var Buffer = Java.use("okio.Buffer");
                        var buf = Buffer.$new();
                        rb.writeTo(buf);
                        body = buf.readUtf8();
                    }
                    if (/run|sport|track|point|record|pace|distance|step/i.test(url + body)) {
                        console.log("\n" + TAG + " ===== REQUEST " + method + " " + url);
                        console.log(TAG + " HEADERS:\n" + hdr);
                        console.log(TAG + " BODY:\n" + body);
                    }
                } catch (e) {}
                return this.newCall(req);
            };
        } catch (e) { console.log(TAG + " hook " + cls + " fail: " + e); }
    }
    hookOkHttp("okhttp3.OkHttpClient");

    /* ---------- 3. 打印所有可能是签名的工具函数 ---------- */
    ["com.xiaobudian.util.SignUtil", "com.xiaobudian.utils.SignUtils",
     "com.xiaobudian.net.SignHelper", "com.xiaobudian.common.utils.MD5Utils"].forEach(function (n) {
        try {
            var K = Java.use(n);
            K.class.getDeclaredMethods().forEach(function (m) {
                var name = m.getName();
                if (!/sign|encrypt|md5|sha|token|digest/i.test(name)) return;
                try {
                    K[name].overloads.forEach(function (ov) {
                        ov.implementation = function () {
                            var args = Array.prototype.slice.call(arguments).map(function (a) {
                                try { return a === null ? "null" : a.toString(); } catch (e) { return "?"; }
                            });
                            var r = ov.apply(this, arguments);
                            console.log(TAG + " SIGN " + n + "." + name + "(" + args.join(" | ") + ") => " + r);
                            return r;
                        };
                    });
                    console.log(TAG + " hooked " + n + "." + name);
                } catch (e) {}
            });
        } catch (e) {}
    });

    /* ---------- 4. 拦 SharedPreferences / 设备指纹（风控常见取数点） ---------- */
    try {
        var SP = Java.use("android.app.SharedPreferencesImpl");
        SP.getString.implementation = function (k, d) {
            var v = this.getString(k, d);
            if (/token|uuid|device|user|session|sign/i.test(k)) {
                console.log(TAG + " PREFS " + k + " = " + v);
            }
            return v;
        };
    } catch (e) {}

    console.log(TAG + " loaded. 去 App 里跑一次，日志里找 POST + /run 相关请求。");
});
