// sensor_hook3.c —— 注入 HAL：自己找 MultihalSensors 实例，直接调 postSensorEvent
//
// 背景
//   v1（hook libc read）和 v2（截获 batchThread）都没有被触发，
//   说明 HAL 既不走 libc read，batchThread 也可能没启动。
//   v3 改为：构造函数起线程，自己在进程内存里把 HAL 实例找出来，
//   然后直接调用它的 postSensorEvent 注入加速度。
//
// 找实例的依据（来自 batchThread / postSensorEvent 反汇编）
//   对象首 qword = vptr，指向 impl.kona.so 的 .data.rel.ro（基址+0x11c40 起）
//   [obj+0x30] = VAddressStream*（应指向某个映射区）
//   [obj+0x58] / [obj+0x60] = 事件队列 vector begin/end
//
// 编译
//   clang -target x86_64-pc-linux-gnu -O2 -fPIC -shared -nostdlib \
//         -fno-stack-protector -fno-builtin -o libhoo.so sensor_hook3.c

typedef unsigned long u64;
typedef long i64;
typedef unsigned char u8;
typedef unsigned int u32;
typedef int i32;
typedef float f32;

static i64 sys6(i64 n, i64 a, i64 b, i64 c, i64 d, i64 e, i64 f) {
    i64 ret;
    register i64 r10 __asm__("r10") = d;
    register i64 r8 __asm__("r8") = e;
    register i64 r9 __asm__("r9") = f;
    __asm__ volatile("syscall"
                     : "=a"(ret)
                     : "a"(n), "D"(a), "S"(b), "d"(c), "r"(r10), "r"(r8), "r"(r9)
                     : "rcx", "r11", "memory");
    return ret;
}

#define SYS_read 0
#define SYS_write 1
#define SYS_close 3
#define SYS_lseek 8
#define SYS_nanosleep 35
#define SYS_openat 257
#define AT_FDCWD (-100)
#define O_RDONLY 0

// 以下三个偏移由 native/install_hook.py 从设备上的 impl.kona.so 自动计算后
// 通过编译参数覆盖；不带参数手动编译时使用本机 MuMu 12 实测值。
#ifndef POST_OFF
#define POST_OFF 0xa110ULL     // postSensorEvent 在 impl.kona.so 内的偏移
#endif
#ifndef VTABLE_LO
#define VTABLE_LO 0x11c40ULL   // .data.rel.ro 起点
#endif
#ifndef VTABLE_SPAN
#define VTABLE_SPAN 0x800ULL
#endif

// 步态周期（毫秒）。357ms ≈ 168 步/分，落在服务端 50~300 的区间内。
#ifndef STEP_PERIOD_MS
#define STEP_PERIOD_MS 357
#endif

static void logline(const char *s) {
    i64 n = 0;
    while (s[n]) n++;
    sys6(SYS_write, 2, (i64)s, n, 0, 0, 0);
}

static void sleep_ms(i64 ms) {
    struct { i64 s, ns; } ts;
    ts.s = ms / 1000;
    ts.ns = (ms % 1000) * 1000000;
    sys6(SYS_nanosleep, (i64)&ts, 0, 0, 0, 0, 0);
}

static int strstr_simple(const char *hay, i64 n, const char *needle) {
    i64 m = 0;
    while (needle[m]) m++;
    for (i64 i = 0; i + m <= n; i++) {
        i64 j = 0;
        while (j < m && hay[i + j] == needle[j]) j++;
        if (j == m) return 1;
    }
    return 0;
}

// 从 /proc/self/maps 找 impl.kona.so 的基址
static u64 find_impl_base(void) {
    static char buf[65536];
    i64 fd = sys6(SYS_openat, AT_FDCWD, (i64)"/proc/self/maps", O_RDONLY, 0, 0, 0);
    if (fd < 0) return 0;
    i64 n = sys6(SYS_read, fd, (i64)buf, sizeof(buf) - 1, 0, 0, 0);
    sys6(SYS_close, fd, 0, 0, 0, 0, 0);
    if (n <= 0) return 0;
    buf[n] = 0;
    // 逐行找一个含 impl.kona.so 的最低地址
    for (i64 i = 0; i < n; ) {
        i64 e = i;
        while (e < n && buf[e] != '\n') e++;
        if (strstr_simple(buf + i, e - i, "impl.kona.so")) {
            u64 a = 0;
            for (i64 k = i; k < e && buf[k] != '-'; k++) {
                u8 c = (u8)buf[k];
                u64 d;
                if (c >= '0' && c <= '9') d = c - '0';
                else if (c >= 'a' && c <= 'f') d = c - 'a' + 10;
                else break;
                a = (a << 4) | d;
            }
            if (a) return a;
        }
        i = e + 1;
    }
    return 0;
}

// 读自己进程内存
static int read_mem(i64 fd, u64 addr, void *out, i64 len) {
    if (sys6(SYS_lseek, fd, (i64)addr, 0, 0, 0, 0) < 0) return 0;
    i64 got = sys6(SYS_read, fd, (i64)out, len, 0, 0, 0);
    return got == len;
}

// V2_1::Event（实测 80 字节）
typedef struct {
    i64 timestamp;
    i32 sensorHandle;
    i32 sensorType;
    f32 x, y, z;
    i32 status;
    u8 tail[80 - 0x20];
} SensorEvent;

static u64 g_base = 0;
static void *g_obj = 0;

// 在可写匿名段里找 vptr 落在 .data.rel.ro 的对象
static void *hunt_instance(u64 base) {
    static char maps[65536];
    i64 fd = sys6(SYS_openat, AT_FDCWD, (i64)"/proc/self/maps", O_RDONLY, 0, 0, 0);
    if (fd < 0) return 0;
    i64 n = sys6(SYS_read, fd, (i64)maps, sizeof(maps) - 1, 0, 0, 0);
    sys6(SYS_close, fd, 0, 0, 0, 0, 0);
    if (n <= 0) return 0;
    maps[n] = 0;

    i64 mfd = sys6(SYS_openat, AT_FDCWD, (i64)"/proc/self/mem", O_RDONLY, 0, 0, 0);
    if (mfd < 0) { logline("[HOOK3] open mem fail\n"); return 0; }

    u64 lo = base + VTABLE_LO, hi = base + VTABLE_LO + VTABLE_SPAN;
    static u8 page[4096];

    for (i64 i = 0; i < n; ) {
        i64 e = i;
        while (e < n && maps[e] != '\n') e++;
        // 解析 start-end + 权限
        i64 k = i;
        u64 s = 0, t = 0;
        while (k < e && maps[k] != '-') {
            u8 c = (u8)maps[k];
            u64 d;
            if (c >= '0' && c <= '9') d = c - '0';
            else if (c >= 'a' && c <= 'f') d = c - 'a' + 10;
            else break;
            s = (s << 4) | d; k++;
        }
        if (k < e && maps[k] == '-') {
            k++;
            while (k < e && maps[k] != ' ') {
                u8 c = (u8)maps[k];
                u64 d;
                if (c >= '0' && c <= '9') d = c - '0';
                else if (c >= 'a' && c <= 'f') d = c - 'a' + 10;
                else break;
                t = (t << 4) | d; k++;
            }
        }
        int writable = 0;
        while (k < e && maps[k] == ' ') k++;
        if (k + 3 <= e && maps[k] == 'r' && maps[k + 1] == 'w') writable = 1;

        if (writable && t > s && (t - s) <= (8ULL << 20)) {
            for (u64 a = s; a + 8 <= t; a += 8) {
                if (!read_mem(mfd, a, page, 8)) break;
                u64 v = *(u64 *)page;
                if (v >= lo && v < hi) {
                    // 验证 [obj+0x30] 是一个合理指针
                    u64 p30 = 0;
                    if (read_mem(mfd, a + 0x30, page, 8)) p30 = *(u64 *)page;
                    if (p30 > 0x1000 && p30 < 0x800000000000ULL) {
                        sys6(SYS_close, mfd, 0, 0, 0, 0, 0);
                        logline("[HOOK3] instance candidate found\n");
                        return (void *)a;
                    }
                }
            }
        }
        i = e + 1;
    }
    sys6(SYS_close, mfd, 0, 0, 0, 0, 0);
    return 0;
}

__attribute__((constructor)) static void on_load(void) { logline("[HOOK3] library loaded\n"); }

static void *worker(void *arg) {
    (void)arg;
    logline("[HOOK3] worker start\n");
    for (int i = 0; i < 300 && !g_base; i++) {
        g_base = find_impl_base();
        if (!g_base) sleep_ms(100);
    }
    if (!g_base) { logline("[HOOK3] impl.kona.so NOT FOUND\n"); return 0; }
    logline("[HOOK3] impl.kona.so base found\n");

    while (!g_obj) {
        g_obj = hunt_instance(g_base);
        if (!g_obj) sleep_ms(500);
    }

    static SensorEvent ev;
    u64 t_ms = 0;
    void (*post)(void *, const void *) = (void (*)(void *, const void *))(g_base + POST_OFF);
    u8 *p = (u8 *)&ev;

    for (;;) {
        sleep_ms(20);            // 50Hz，满足步态检测的采样率要求
        t_ms += 20;

        // 2.8Hz ≈ 168 步/分，三角波近似正弦（避免依赖 libm）
        u64 period = STEP_PERIOD_MS;         // ms 一个步态周期
        u64 ph = t_ms % period;
        // -1..1 三角波
        i64 tri;                             // 用整数算，避免浮点除法抖动
        if (ph < period / 2) tri = (i64)ph * 2 - (i64)(period / 2);
        else                 tri = (i64)(period / 2) - ((i64)ph - (i64)(period / 2)) * 2;
        f32 s = (f32)tri / (f32)(period / 2);   // -1..+1

        // 1) 加速度 handle 0：垂直 9.8±3.6，水平 ±1.3
        for (unsigned i = 0; i < sizeof(ev); i++) p[i] = 0;
        ev.timestamp = (i64)t_ms * 1000000LL;
        ev.sensorHandle = 0;
        ev.sensorType = 1;
        ev.x = 0.10f + 1.30f * s;
        ev.y = 9.80f + 3.60f * s;
        ev.z = 0.20f + 0.50f * s;
        post(g_obj, &ev);

        // 2) 每 200ms 附带方向与陀螺（供地图朝向/姿态）
        if ((t_ms % 200) == 0) {
            u64 ph2 = (t_ms / 200) & 1;
            for (unsigned i = 0; i < sizeof(ev); i++) p[i] = 0;
            ev.timestamp = (i64)t_ms * 1000000LL;
            ev.sensorHandle = 3;
            ev.sensorType = 3;
            ev.x = -174.30f + (ph2 ? -12.0f : 12.0f);
            ev.y = -63.60f + (ph2 ? -5.0f : 5.0f);
            ev.z = (ph2 ? -4.0f : 4.0f);
            post(g_obj, &ev);

            for (unsigned i = 0; i < sizeof(ev); i++) p[i] = 0;
            ev.timestamp = (i64)t_ms * 1000000LL;
            ev.sensorHandle = 1;
            ev.sensorType = 4;
            ev.x = 1.2f * s;
            ev.y = 0.6f * s;
            ev.z = 0.4f * s;
            post(g_obj, &ev);
        }
    }    return 0;
}

extern int pthread_create(u64 *thread, const void *attr, void *(*start)(void *), void *arg);

__attribute__((constructor)) static void start_worker(void) {
    u64 th = 0;
    pthread_create(&th, 0, worker, 0);
}
