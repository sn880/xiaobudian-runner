# 完整操作指南

本指南对应实测通过的环境：**Windows + MuMu Player 12（Android 12，x86_64，root）+ 小步点 v2.6.6**。
一次实测成绩：3.03 km / 6'00" 配速 / 167 步频，记录页【达标】、计入成绩 +1。

---

## 1. 原理总览

```
gen_track.py → stitch_start.py → out/route_credit.json
                                     │
MuMuManager tool location ←──────────┘
        │ GPS（HAL 层）
        ▼
小步点 App ── 传感器 ── sensors HAL（libhoo.so 注入 50Hz 步态波形）
        │
        └── App 自己计算、自己签名、自己上传
```

- **定位**：不用 Android 的 mock provider（`isFromMockProvider()` 会被判作弊），用 MuMu 官方接口 `MuMuManager.exe control -v 0 tool location` 直接写 HAL 位置。
- **步频**：模拟器加速度恒定 `(0.10, 9.80, 0.20)`，App 自己数步数得 0；向传感器 HAL 注入 50Hz 的步态三角波后，App 数到 166~167 步/分。
- **围栏**：App 用 `shared_prefs/map_location.xml`（高德定位缓存）判是否在围栏内；这个缓存会被高德 SDK 改写。封掉高德定位域名，再把它钉在围栏内即可。
- **提交**：全程不碰 `headerSign`（AES + RSA + MD5），由 App 自己生成并签名。

---

## 2. 依赖清单

| 软件 | 版本 / 要求 | 用途 | 获取 |
|---|---|---|---|
| MuMu Player 12 | 必须 12（不要雷电/夜神/BlueStacks） | 提供可写的 x86_64 HAL、root、官方定位接口 | https://mumu.163.com/ |
| Android Platform Tools | 任意新版 | adb 连接 | https://developer.android.com/studio/releases/platform-tools |
| Python | 3.8+（实测 3.10） | 所有控制脚本 | https://www.python.org/ |
| LLVM clang | 支持 x86-64 目标 | 编译 `sensor_hook3.c`（`-nostdlib`，不需要 NDK） | https://github.com/llvm/llvm-project/releases |
| pyelftools | ≥0.29 | 解析 HAL 的 ELF 符号 / 段偏移 | `pip install pyelftools` |
| 小步点 App | v2.6.6 实测 | 目标 App | 模拟器内登录 |

模拟器设置：

1. 「设置中心 → 其他 → 开启 root 权限」
2. 性能：CPU ≥ 4 核、内存 ≥ 4GB（要连续驱动 17 分钟）
3. 分辨率保持 1080×1920，`wm density 480`（默认 280 会让 Flutter 按 617×1097dp 排版，按钮被挤出屏幕）

不需要：Android NDK、Android Studio、Root 真机、Frida、mitmproxy、Magisk/LSPosed/Xposed。
> 注：小步点带网易易盾加固，frida-server 一注入就会被运行时特征检测拦下，所以本方案完全不使用 Frida。

---

## 3. 模拟器初始化

```powershell
adb connect 127.0.0.1:16384
adb -s 127.0.0.1:16384 shell "getprop sys.boot_completed"   # 1
adb -s 127.0.0.1:16384 root
adb -s 127.0.0.1:16384 shell id                              # uid=0(root)
adb -s 127.0.0.1:16384 shell wm size 1080x1920
adb -s 127.0.0.1:16384 shell wm density 480
```

MuMu 多开实例端口从 16384 递增（16385/16386…），对应改 `config.json` 的 `adb_serial` 与 `mumu_instance`。

`MuMuManager info -v 0` 中 `is_android_started` 必须是 `true`。若模拟器在跑却返回 `false`：

```powershell
& $MM control -v 0 shutdown
Get-Process | Where-Object {$_.Name -match 'MuMuVMM|MuMuNx'} | Stop-Process -Force
Start-Sleep -Seconds 3
& $MM control -v 0 launch
# 等约 45 秒
adb disconnect; adb connect 127.0.0.1:16384
```

---

## 4. 一次性部署：HAL 步频注入

`native/install_hook.py` 自动完成以下全部步骤，下面记录原理，便于排错。

### 4.1 确认 HAL 结构

```powershell
adb shell "ls /vendor/bin/hw/ | grep sensors"
# android.hardware.sensors@2.1-service.multihal
adb shell "cat /vendor/etc/sensors/hals.conf"
# android.hardware.sensors@2.1-impl.kona.so
```

实现库在 `/system/vendor/lib64/hw/android.hardware.sensors@2.1-impl.kona.so`，ELF 头 `e_machine = 62`（x86_64）。

### 4.2 取两个偏移

- `postSensorEvent`：在 `.dynsym` 里找含 `postSensorEvent` 的符号，`st_value` 即偏移（本机 0xa110）
- `.data.rel.ro`：vtable 所在段，`sh_addr` 为起点（本机 0x11c40），`sh_size` 向上取整到 0x800

换 MuMu 版本后偏移会变。`install_hook.py` 每次都会重新计算并通过 `-DPOST_OFF=...` 等编译参数注入，不需手改源码。

### 4.3 事件结构与注入内容

`V2_1::Event` 实测 80 字节：

| 偏移 | 字段 |
|---|---|
| 0x00 | i64 timestamp（ns） |
| 0x08 | i32 sensorHandle |
| 0x0C | i32 sensorType（1=加速度，3=方向，4=陀螺） |
| 0x10 / 0x14 / 0x18 | f32 x / y / z |
| 0x1C | i32 status |
| 0x20–0x4F | 补齐到 80 字节 |

`libhoo.so` 的 constructor 起线程：

1. 读 `/proc/self/maps` 找 `impl.kona.so` 基址
2. 扫描可写内存，找首 qword 落在 `base+.data.rel.ro` 区间、且 `[obj+0x30]` 像合法指针的对象 → `MultihalSensors` 实例
3. 每 20ms 调一次 `base + postSensorEvent 偏移`：
   - handle 0（加速度）：50Hz，周期 357ms 三角波；`x=0.10+1.30s`，`y=9.80+3.60s`，`z=0.20+0.50s`
   - 每 200ms 附带 handle 3（方向）与 handle 1（陀螺），供地图朝向
4. 步频约 168 步/分，落在 50~300 区间

**两个决定成败的参数（不要改）**：

- 频率必须 **50Hz**：App 跑步时把加速度注册为 15Hz；5Hz 方波会被数步算法滤掉（步频只出 3）
- 波形必须连续（三角波/正弦），周期 357ms，不要方波

### 4.4 编译

```powershell
clang -target x86_64-pc-linux-gnu -O2 -fPIC -shared -nostdlib `
  -fno-stack-protector -fno-builtin `
  -DPOST_OFF=0xa110ULL -DVTABLE_LO=0x11c40ULL -DVTABLE_SPAN=0x800ULL `
  -o build/libhoo.so native/sensor_hook3.c
```

### 4.5 注入方式：DT_NEEDED 等长替换

`LD_PRELOAD` 会被 Android 10+ 的 init 忽略，wrapper 脚本 init 不接受，唯一稳的是改 HAL 的 `.dynstr`：

```
libfmq.so\0  →  libhoo.so\0   （两者都是 9 字符 + NUL，共 10 字节）
```

`libfmq.so` 在 HAL 的 `DT_NEEDED` 里但实际未被使用。库名必须保持 9 个字符（`libhoo.so`），不能改成 `libhook.so` 之类的 10 字符名，否则会破坏后续所有字符串偏移。

### 4.6 部署与重启

`install_hook.py` 会：

1. 备份原 HAL 到 `/vendor/bin/hw/sensors_hal.real`（只备份一次）
2. push `libhoo.so` 到 `/vendor/lib64/libhoo.so`，chmod 644
3. push 修改后的 HAL 回去，chmod 755
4. 重启：

```bash
stop vendor.sensors-hal-2-1-multihal
killall -9 android.hardware.sensors@2.1-service.multihal
start vendor.sensors-hal-2-1-multihal
```

**必须 `killall -9`**：只 stop/start 不会替换进程，新库不生效。

### 4.7 验证

不要依赖 logcat（init 把 HAL 的 stderr 丢到 /dev/null）。只看：

```powershell
adb shell "grep -c libhoo /proc/$(adb shell pidof android.hardware.sensors@2.1-service.multihal)/maps"
# 应为 4
adb shell dumpsys sensorservice
# Recent Sensor events → 3-axis Accelerometer 最近 50 条应在 6.2~13.4 之间连续起伏
```

实测界面步频读数 **166~167**。

### 4.8 还原

```powershell
python native/install_hook.py --phase restore
```

---

## 5. 每局流程

> 只在 06:00–11:59 / 12:00–21:59 两个窗口内开始学分跑。

### 5.1 生成路线

```powershell
python gen_track.py --dist 7000 --pace 366 --out out/base.json
python stitch_start.py --route out/base.json --dist 2802 --out out/route_credit.json
python fence_check.py out/route_credit.json
```

`gen_track.py` 生成按围栏长轴摆放的 400m 跑道：直道 85m、半圆半径 33m + 车道 1.2m，单圈 384.9m；按弧长 1.2m 等距重采样；速度约束在 1.85~3.40 m/s，对应配速 3'30"~10'00"。
`stitch_start.py` 找到离固定点最近的点，接一段 8.8m 的 1.2m 等距接驳，从那里截断，得到 **2335 点 / 2802m / 1026s / 配速 366"/km / 最大点距 1.27m**，起点恰为配置的固定点（示例为 2 号点）。

路线参数：

| 参数 | 值 |
|---|---|
| 步频（注入） | ~168 步/分 |
| 配速 | 6'06"/km（实测结算 6'00"） |
| 里程 | 2802m（≥2500，留 App 丢点余量） |
| 轨迹范围 | 153m × 68m，围栏 260m × 145m |

### 5.2 布置环境

```powershell
adb -s 127.0.0.1:16384 shell settings put global http_proxy :0
python apply_hosts.py
python set_fence.py
python driver_smooth.py --approach
```

- `apply_hosts.py`：把四行 `127.0.0.1 apilocate.amap.com / restsdk.amap.com / mobile.amap.com / a.amap.com` 追加进 `/system/etc/hosts`，阻止高德改写缓存。
- `set_fence.py`：force-stop 后用 `adb push` 写 `map_location.xml`（**不要用 shell echo/printf**，反斜杠会损坏 XML），`chown` 成 App 的 uid（MuMu 上通常 10042），`chmod 660`。
- `driver_smooth.py --approach`：把 GPS 从当前位置平滑走到路线起点，避免开局出现长直线。

`set_fence.py` 写入的坐标必须与 `tool location` 一致，且**不加任何偏移**。
> 网上流传的"纬度 +0.0034、经度 +0.0109"补偿是错误的：实测 `tool location` 写入值 = App 显示值，加了偏移会跑到田径场东北方向约一公里。

### 5.3 App 内操作

1080×1920 @ 480dpi：

1. 首页底部圆形跑步按钮 `input tap 540 1812`
2. 切到「学分跑」标签（时间在窗口内时播放键变黄）
3. 播放键 `input tap 540 1715` → 进入 `RunAdvancedActivity`（地图出现白色圆圈的打卡点）
4. 可 `python ui_flow.py start` 代劳（建议先手动确认一次坐标）

如果提示「当前在有效范围外」或「当前不在有效时间内」，见排错表。

### 5.4 驱动轨迹

```powershell
python driver_smooth.py --route out/route_credit.json
```

- 按墙钟时间推进，不做加速回放
- 单点间距 1.2m，单次突进上限 2.5m；落后就跳过该点，不猛跳
- 正常结束输出：`完成：发送 2335 点，跳过突进 0 点，耗时 17:05`
- 跑步中可随时看面板：左下箭头进入，配速 5'30"~6'30"、步频 160~170

### 5.5 结束并提交

1. `input tap 95 1388` 进入独立跑步面板
2. `input tap 540 1652` 暂停
3. **长按**结束按钮 2.5 秒：`input swipe 352 1680 352 1680 2500`（单击无效）
4. `input tap 282 1785` 确认结束运动

或 `python ui_flow.py finish`。

结算框显示「本次跑步已满足所有要求！」→ 提交 → 弹出「恭喜您成绩达标」→「我的 → 查看记录」该条盖绿章【达标】，顶部「计入成绩」+1。

---

## 6. 服务端规则与本地字段

`/data/data/run.xbud.android/files/mmkv/mmkv.default` 里的 `sp_run_rule`：

```json
{
  "dayGoal": 0, "maxRunTime": 0,
  "minDistance": 2500,
  "minRunTime": 0, "minSteps": 0,
  "pauseTime": 900,
  "speedBottom": 10.0, "speedTop": 3.5,
  "stepBottom": 50, "stepTop": 300,
  "validTime": [{"end": "21:59:00", "start": "12:00:00"}],
  "weekCountGoal": 7
}
```

结算记录字段（`sp_key_share_data` 示例）：

```json
{
  "avgStepFreq": 167, "isCheat": 0, "unCompleteReason": 0,
  "complete": true, "isUpload": true, "sportType": 4,
  "totalDis": 3030, "totalTime": 1080,
  "validDis": 3030, "validTime": 1080
}
```

`avgStepFreq` 必须在 [50,300]，`unCompleteReason` 必须为 0，学分跑才会盖【达标】。
时间窗口由服务端按请求到达时间判定：改本地系统时间到窗口内，界面时间变了但提示仍是「不在有效时间内」；报文里的 `t` 恒为 `"0"`，不是时间戳。

---

## 7. 其它说明

- 上传前如开着 Cloudflare WARP，国内线路会被拖慢到上传超时：`warp-cli.exe disconnect`。
- App 启动时可能被 MSA 安全组件搞崩，需要替换应用目录下的 `libmsaoaidsec.so`（MuMu 社区有对应补丁；本仓库不分发第三方二进制，请自行获取并确认来源）。
- 软件版本升级后先重跑 `python native/install_hook.py --phase check`；若 HAL 架构变成 arm64，`install_hook.py` 会自动选 `aarch64-linux-gnu` 目标，但需要重新验证偏移与加载。
- 实测版本的小步点把密码明文存在 MMKV 里，这是 App 自身的安全问题；本项目不读取、不存储账号凭据。
- 本仓库不包含任何抓包、账号 token、设备数据或第三方 APK。
