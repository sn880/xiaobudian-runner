# xiaobudian-runner

小步点（`run.xbud.android`）校园学分跑自动化工具集 —— 在 Windows + MuMu 模拟器 12 上，用 **HAL 级虚拟定位 + 传感器注入** 让 App 自己完成一次被服务端认可的学分跑。

> 实测环境：Windows + MuMu Player 12（Android 12，x86_64，root）+ 小步点 v2.6.6
> 实测结果：**3.03 公里 / 6'00" 配速 / 167 步频**，记录页盖绿章【达标】，顶部「计入成绩」+1

全程**不碰报文加密**：请求头 `headerSign` 的 AES + RSA + MD5 完全没动，所有数据都由 App 自己根据模拟器里"真实"的定位和传感器计算，并由 App 自己签名上传。

---

## 它是怎么工作的

服务端下发的校验规则（从 App 本地 `mmkv` 挖出）只有四项：里程、配速、步频、打卡点 + 时间窗口。项目围绕这四项做了四件事：

| 环节 | 做法 | 代码 |
|---|---|---|
| 虚拟定位 | 用 MuMuManager 的 `tool location` 直接写 HAL 定位（App 拒绝 Android mock provider，但吃 HAL 位置）；按墙钟 1.2m 等距推进、限制单次突进 | `driver_smooth.py` |
| 虚拟步频 | 编译 `libhoo.so`，等长替换传感器 HAL 的 `DT_NEEDED`（`libfmq.so` → `libhoo.so`）；constructor 里找 `MultihalSensors` 实例，50Hz 调 `postSensorEvent` 注入 357ms 周期的三角波（≈168 步/分） | `native/sensor_hook3.c`、`native/install_hook.py`、`native/patch_multihal.py` |
| 围栏 | 从 App 的 `mmkv` 取四边形围栏；封高德定位域名 + 把 `shared_prefs/map_location.xml` 钉在围栏内；`tool location` 加零偏移 | `apply_hosts.py`、`set_fence.py` |
| 轨迹 | 按围栏长轴摆"直道 85m + 半圆 R=34.2m"的真实跑道，按弧长重采样；起点接驳到固定打卡点 | `gen_track.py`、`stitch_start.py`、`fence_check.py` |

关键结论（都经过实测）：

- **坐标系**：`tool location` 写入什么，App 就显示什么，**不要加任何 GCJ-02/WGS-84 偏移**。
- **采样率**：步频注入必须 **50Hz**（20ms）；App 跑步时把加速度注册成 15Hz，5Hz 方波只会得到步频 3。波形用连续三角波，不要方波。
- **重启 HAL 必须 `killall -9`**：只 `stop` + `start` 不会换进程，新库不生效。
- **时间窗口由服务端判定**：改本地系统时间没用，只能在 06:00–11:59 / 12:00–21:59 内开始。
- **运行环境仅 MuMu 12**：它的传感器 HAL 是 x86_64 的 `android.hardware.sensors@2.1-service.multihal`，可以直接用 clang 交叉编译注入；雷电/夜神/BlueStacks 的 HAL 结构不同。

---

## 目录结构

```
xiaobudian-runner/
├── README.md
├── LICENSE
├── requirements.txt
├── config.example.json        # 复制为 config.json 后修改
├── xbd_config.py              # 配置加载（内置示例占位坐标，不含真实校区信息）
├── device.py                  # adb / MuMuManager 封装
│
├── gen_track.py               # 生成 400m 跑道形状的路线
├── stitch_start.py            # 把起点接到固定打卡点
├── fence_check.py             # 离线校验：围栏 / 间距 / 配速 / 里程
├── apply_hosts.py             # 封高德定位域名
├── set_fence.py               # 钉 map_location.xml
├── fence_guard.py             # 可选：持续重写 map_location.xml
├── pin_start.py               # 把 GPS 钉到路线起点
├── driver_smooth.py           # 按真实时间驱动 GPS
├── gen_fast.py                # 匀速路线（休闲跑刷里程实验用）
├── prepare_resume.py          # 从路线末点续接一段（补偿 App 丢点）
├── ui_flow.py                 # adb 点击辅助（开始 / 结束）
│
├── native/
│   ├── sensor_hook3.c         # 步频注入库源码
│   ├── patch_multihal.py      # ELF DT_NEEDED 等长替换
│   └── install_hook.py        # 一键 pull → 解析偏移 → 编译 → 部署 → 验证
│
├── docs/
│   ├── GUIDE.md               # 完整操作指南（含排错）
│   ├── PROTOCOL.md            # 协议 / 规则逆向记录
│   └── TROUBLESHOOTING.md     # 症状速查表
│
├── examples/hosts.txt
├── tests/test_route.py        # 离线自检（无需模拟器）
└── experimental/              # 研究性工具：协议重放、路线生成器（非主路线）
```

---

## 环境要求

**必须**

- Windows 10/11
- [MuMu Player 12](https://mumu.163.com/)（设置里打开 **root 权限**；分辨率 1080×1920；建议 4 核 / 4GB 以上）
- Android Platform Tools（`adb`，加入 PATH；不要用模拟器自带的旧 adb）
- Python 3.8+（实测 3.10）
- 小步点 App，已登录（登录/验证码/扫码均不涉及）

**仅部署步频注入时需要**

- LLVM clang（`clang --print-targets` 里要有 x86-64），用于交叉编译 `sensor_hook3.c`；不需要 NDK、Android Studio
- Python 包 `pyelftools`（解析 ELF 偏移）

**不需要**

- 真机 / root 手机 / Magisk / LSPosed / Xposed / Frida / mitmproxy
- 报文签名还原（`headerSign` 由 App 自己算）

---

## 快速开始

### 0. 安装依赖并准备配置

```powershell
git clone <REPO_URL> xiaobudian-runner
cd xiaobudian-runner
pip install -r requirements.txt

# 复制配置：改 mumu_manager 路径、adb_serial、校区坐标
copy config.example.json config.json
```

先做一次离线自检（不需要模拟器）：

```powershell
python -m unittest discover -s tests -v
```

### 1. 模拟器初始化（每台机器一次）

```powershell
adb connect 127.0.0.1:16384
adb -s 127.0.0.1:16384 shell "getprop sys.boot_completed"   # 输出 1
adb -s 127.0.0.1:16384 root
adb -s 127.0.0.1:16384 shell id                              # uid=0(root)
adb -s 127.0.0.1:16384 shell wm size 1080x1920
adb -s 127.0.0.1:16384 shell wm density 480                  # 必须是 480，否则 Flutter 布局错位
```

启动 MuMu 时若 `MuMuManager info -v 0` 显示 `is_android_started: false` 但模拟器其实在跑（状态缓存脱节）：

```powershell
& $MM control -v 0 shutdown
Get-Process | Where-Object {$_.Name -match 'MuMuVMM|MuMuNx'} | Stop-Process -Force
& $MM control -v 0 launch
# 等约 45 秒后重新 adb connect
```

### 2. 一次性部署：给 HAL 装步频注入

```powershell
python native/install_hook.py --phase check    # 检查 adb root、HAL 文件是否存在
python native/install_hook.py                  # pull → 解析偏移 → 编译 → patch → 推回 → 重启 HAL → 验证
```

装好后看两个证据：

1. `grep -c libhoo /proc/$(pidof ...)/maps` 输出 **4**
2. `dumpsys sensorservice` 的 Recent Sensor events 里加速度在 **6.2 ~ 13.4** 之间连续起伏（不再恒为 0.10, 9.80, 0.20）

> 换 MuMu 版本后偏移会变，不用改源码：`install_hook.py` 每次都重新从设备上的 `impl.kona.so` 计算 `postSensorEvent` 偏移与 `.data.rel.ro` 区间，并通过 `-D` 传入。
> 还原 original HAL：`python native/install_hook.py --phase restore`。

### 3. 每局流程

**① 生成路线**（在时间窗口内操作）

```powershell
# 先生成 7000m 底稿（留足余量），再由 stitch 截到 2802m；实测为 2335 点 / 17:05
python gen_track.py --dist 7000 --pace 366 --out out/base.json
python stitch_start.py --route out/base.json --dist 2802 --out out/route_credit.json
python fence_check.py out/route_credit.json        # 必须显示「校验: 通过」
```

**② 布置围栏与 GPS**

```powershell
adb -s 127.0.0.1:16384 shell settings put global http_proxy :0   # 清掉残留抓包代理
python apply_hosts.py            # 封高德定位域名（首次）
python set_fence.py              # force-stop App + 钉 map_location.xml 到固定点
python driver_smooth.py --approach   # 让 GPS 平滑走到路线起点，避免开局闪现
```

**③ App 内开始学分跑**

在模拟器里：首页底部跑步按钮 → **学分跑** 标签 → 播放键（变黄说明可点）→ 进入 `RunAdvancedActivity`（地图出现白色圆圈打卡点）。
也可以用辅助脚本（坐标见下，先自己确认一遍）：

```powershell
python ui_flow.py density      # 设 480dpi
python ui_flow.py start        # 点 跑步按钮 → 播放键
```

**④ 立刻驱动轨迹**（按真实时间，约 17 分钟）

```powershell
python driver_smooth.py --route out/route_credit.json
```

看到 `完成：发送 2335 点，跳过突进 0 点，耗时 17:05` 即推送结束。

**⑤ 结束并提交**（必须长按结束按钮 2.5 秒；单击无效）

- 点左下角箭头进入独立跑步面板 → 暂停 → 长按结束 2.5s → 确认结束运动
- 或 `python ui_flow.py finish`
- 结算框显示「本次跑步已满足所有要求！」，提交后弹出「恭喜您成绩达标」
- 在「我的 → 查看记录」确认：该记录盖绿章【达标】，顶部「计入成绩」+1

### 界面坐标（1080×1920 @ 480dpi，v2.6.6 实测）

| 动作 | 坐标 / 命令 |
|---|---|
| 首页跑步按钮 | `input tap 540 1812` |
| 播放键（开始） | `input tap 540 1715` |
| 进入跑步面板 | `input tap 95 1388` |
| 暂停 | `input tap 540 1652` |
| 结束（长按 2.5s） | `input swipe 352 1680 352 1680 2500` |
| 确认结束运动 | `input tap 282 1785` |

坐标会随分辨率/版本漂移，换环境后用抓屏或 `uiautomator` 重新标定，并更新 `config.json` 的 `ui` 段。

---

## 服务端校验规则（实测，2026-12）

来自 App 本地 `mmkv.default` 的 `sp_run_rule`：

| 项 | 要求 |
|---|---|
| 里程 | ≥ 2500 m（建议路线留余量到 2800 m，App 会丢弃部分点） |
| 配速 | 3'30" ~ 10'00" /km |
| 步频 | 50 ~ 300 步/分（强制，必须 > 0） |
| 打卡点 | 必须依次经过系统随机分配的打卡点（真实跑道上绕圈自然经过） |
| 暂停 | ≤ 900 秒 |
| 时间窗口 | 06:00–11:59、12:00–21:59（服务端判定，改本地时间无效） |
| 次数 | 每周上限 7 次、学期目标 60 次（不要短时间刷太密） |

---

## 适配自己的校区 / 场地

仓库内置的是**虚构示例坐标**（不指向任何真实校区），仅用于让脚本与自检开箱可跑。真实坐标请从你自己设备的 `mmkv` 读取后写进本地 `config.json`，不要把真实校区坐标提交到公开仓库：

1. 用 `adb root` 后读取 `/data/data/run.xbud.android/files/mmkv/mmkv.default` 里的 `sp_geo_fence`（四边形顶点）与打卡点坐标。
2. 把 `fence`、`checkpoints`、`start_point`、`center` 填进 `config.json`（`config.json` 已在 `.gitignore` 中）。
3. `python gen_track.py --dist 7000 --out out/base.json`，看输出里「围栏内」是否 100%。
4. `python stitch_start.py --route out/base.json --dist 2802 --out out/route_credit.json`，`python fence_check.py` 必须通过。

---

## 常见问题

完整对照见 [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)，高频几条：

| 症状 | 原因 / 处理 |
|---|---|
| 步频恒为 0 | HAL 注入没生效：检查 `libhoo` 映射数、是否 `killall -9`、是否没重开 HAL |
| 步频只有 3 | 注入频率太低或用了方波；必须 50Hz + 357ms 周期三角波 |
| 提示「在有效范围外」 | `map_location.xml` 被高德改回；`apply_hosts.py` 是否生效、是否给 `tool location` 加了偏移 |
| 提示「不在有效时间内」 | 真实时间不在窗口，只能等；服务端按请求到达时间判定 |
| 地图上一条横穿屏幕的长直线 | 起跑位置和路线首点不一致：先 `set_fence.py` + `driver_smooth.py --approach` 再点开始 |
| 轨迹一格一格跳 | 点间距/突进限制问题：保持 1.2m 重采样与 `--max-lead 2.5` |
| `tool location` 返回 -201 | MuMuManager 状态脱节：shutdown → 强杀 MuMuVMM* → launch → 重连 adb |
| 地图跑到田径场东北方向一公里 | 坐标系偏移加反了：偏移归零 |
| 上传超时 | 断开 Cloudflare WARP 等代理 |
| 找不到暂停/结束按钮 | 先点左下角箭头进独立面板；结束必须长按 2.5s；density 必须是 480 |
| 启动 App 被 MSA 安全组件搞崩 | MuMu 上需替换应用的 `libmsaoaidsec.so`（见 docs/GUIDE.md） |
| 打开 H5 报 `ERR_PROXY_CONNECTION_FAILED` | `adb shell settings put global http_proxy :0` |

---

## 更多文档

- [docs/GUIDE.md](docs/GUIDE.md) —— 完整操作指南、依赖说明、HAL 注入细节、坐标标定
- [docs/PROTOCOL.md](docs/PROTOCOL.md) —— 接口、`headerSign` 结构、加密结论、本地规则与记录字段
- [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) —— 症状 → 原因 → 处理
- [experimental/README.md](experimental/README.md) —— 协议重放 / 路线生成器等研究工具（未验证路线）

---

## 隐私说明

仓库内**不含**任何真实校区坐标、账号凭据、抓包数据、设备标识或第三方 APK；示例配置是虚构占位坐标。
`.gitignore` 默认忽略 `config.json`、`out/`、`build/`、`captures/`，请勿把本地实测数据提交到公开仓库。

## License

[MIT](LICENSE)。本项目仅供学习与技术交流使用，使用产生的后果由使用者自行承担。
