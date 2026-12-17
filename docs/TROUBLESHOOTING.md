# 排错速查

按症状查。命令默认 `adb_serial = 127.0.0.1:16384`、`mumu_instance = 0`。

| 症状 | 原因 | 处理 |
|---|---|---|
| 步频恒为 0 | HAL 注入没生效；加速度还是 MuMu 的恒定值 | 查 `grep -c libhoo /proc/$(pidof android.hardware.sensors@2.1-service.multihal)/maps` 是否为 4；重启 HAL 是否 `killall -9`；`dumpsys sensorservice` 看加速度是否变化 |
| 步频只有 3 | 注入频率太低（5Hz）或用了方波 | 必须 50Hz（20ms 一次）+ 357ms 周期三角波 / 正弦 |
| `dumpsys` 里波形没变化 | 只 stop/start 没换进程 | `stop <svc>; killall -9 <proc>; start <svc>` |
| 提示「在有效范围外」 | `map_location.xml` 被高德改回，或 GPS 被加了偏移 | 确认 `apply_hosts.py` 已生效；`set_fence.py` 重新钉；偏移归零（`tool location` 不要加补偿） |
| 提示「不在有效时间内」 | 真实时间不在 06:00–11:59 / 12:00–21:59 | 只能等窗口；改本地系统时间无效（服务端按请求到达时间判定） |
| 地图上一条横穿屏幕的长直线 | 起跑位置与路线首点不一致 | 先 `set_fence.py` + `driver_smooth.py --approach`，再点开始 |
| 轨迹一格一格跳 / 闪现 | 点间距过大或卡顿后猛追 | 保持 1.2m 等距重采样与 `--max-lead 2.5`；卡顿只会跳过点 |
| 地图显示位置偏到田径场东北约 1km | 坐标系补偿加反了 | 去掉所有偏移，`OFF_LAT = OFF_LNG = 0` |
| 轨迹形状是椭圆、部分点越界 | 用椭圆近似了跑道 | 用 `gen_track.py`（直道 + 半圆），并 `fence_check.py` 验证越界 0 |
| 提示 `ERR_PROXY_CONNECTION_FAILED` | 残留 mitmproxy 代理 | `adb shell settings put global http_proxy :0` |
| 读 App 内存后 App 立刻退出 | 易盾检测 `/proc/pid/mem` 访问 | 放弃内存路线，用本项目的 HAL 注入 |
| `tool location` 返回 `-201 player not running` | MuMuManager 状态缓存与实际虚拟机脱节 | `control shutdown` → 强杀 `MuMuVMM*` / `MuMuNx*` → `control launch` → 等 45s → 重新 `adb connect` |
| 点不到按钮 / 布局错乱 | density 不是 480 | `adb shell wm density 480`（1080×1920 下得到 360×640dp） |
| 找不到暂停 / 结束按钮 | 学分跑是独立面板，按钮在面板里且是隐形热区 | 先点左下箭头（95,1388）进面板；暂停 (540,1652)；结束必须**长按 2.5s** (352,1680)；确认 (282,1785) |
| `uiautomator dump` 报 could not get idle state | Flutter 持续动画，拿不到语义树 | 用抓屏/坐标或 `ui_flow.py` |
| 上传超时 / 很慢 | Cloudflare WARP 等代理绕了国内流量 | `warp-cli.exe disconnect` |
| 启动 App 闪退 | MSA 安全组件与 MuMu 不兼容 | 替换应用目录里的 `libmsaoaidsec.so` 为兼容补丁（第三方，本仓库不分发） |
| 结算画面三项校验不通过 | 里程/配速/步频有一项不在区间，或打卡点没经过 | 看结算框提示；核对规则表（GUIDE.md 第 6 节） |
| 跑完 App 认定里程偏少（约 80%） | App 丢弃了部分 GPS 点 | 路线生成留余量（2802m）；不够可 `python prepare_resume.py 1600` 从末尾续接 |
| `gen_track.py` 生成后接驳变短很多 | `stitch_start.py` 会从离固定点最近的点截断 | 用 `--dist 3800` 生成底稿再接驳，得到约 2802m |
| 换 MuMu 版本后注入无效 | 符号偏移 / vtable 区间变化 | 重跑 `python native/install_hook.py`（自动重新解析偏移）；若架构变 arm64 也由脚本自动选目标，但需重新验证 |
| `install_hook.py` 报找不到 `postSensorEvent` | impl 库名/路径变了，或库被混淆 | `adb shell cat /vendor/etc/sensors/hals.conf` 确认实现库；更新 `config.json` 的 `hal_impl` |
| 推送 HAL 失败（/vendor 只读） | 分区未挂成可写 | 先 `adb root`；`mount -o rw,remount /vendor` 或 `/system/vendor`；MuMu 12 实测可写 |

## 快速体检命令

```powershell
# 设备
adb devices
adb shell getprop sys.boot_completed
adb shell id
adb shell wm size; adb shell wm density

# HAL / 步频
adb shell "grep -c libhoo /proc/$(adb shell pidof android.hardware.sensors@2.1-service.multihal)/maps"
adb shell dumpsys sensorservice | Select-String -Pattern "Recent Sensor events" -Context 0,25

# 定位
adb shell dumpsys location | Select-String "last location"
adb shell cat /data/data/run.xbud.android/shared_prefs/map_location.xml
adb shell cat /system/etc/hosts

# 规则与围栏
adb shell "strings /data/data/run.xbud.android/files/mmkv/mmkv.default | grep -E 'sp_run_rule|sp_geo_fence'"
```
