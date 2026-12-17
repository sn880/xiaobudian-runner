# 协议与本地数据逆向记录

对象：小步点 `run.xbud.android` v2.6.6（Flutter + 原生 Activity），测试环境为 MuMu 12 / Android 12。
本文只记录**实测确认**的事实；未确认的猜测会明确标注。

---

## 1. 接口

API 域名：`https://campusapi.xbud.run`（EdgeOne CDN）。相关域名还有 `verifyapi.xbud.run`、`image.campus.xbud.run`、`h5.campus.xbud.run`。

跑步接口：

```
/v1/sport/run/get_config          跑步配置（规则/时段/阈值）
/v1/sport/run/completed_info      结算信息
/v1/sport/run/get_record_list     记录列表
/v1/sport/run/get_speed_diagram   配速曲线
/v1/sport/run/get_step_diagram    步频曲线
/v1/sport/run/refresh_record      刷新记录
/v1/sport/run/submit_appeal       申诉
/v1/sport/run/get_appeal_info     申诉信息
/v2/sport/run/get_rank_list       排行榜
```

账号 / 工具接口（节选）：

```
/v1/user/login/*  /v1/user/sport_info  /v1/user/home_page_info
/v1/university/get_campus_list  /v1/university/get_class_list  /v1/university/get_course_list
/v1/util/sts  /v1/util/current_time  /v1/util/upload_file
/v1/signin/index_signin  index_signout  index_upload
```

---

## 2. 请求封装（headerSign）

抓包看到的明文 HTTP 报文：

```json
headerSign: {"d":"<AES密文>","h":"<32 hex>","k":"<RSA-1024 加密的 AES key>","p":"101","t":"0"}
body:       {"d":"<AES密文>"}
response:   {"r":"<AES密文>","s":"<签名>"}
```

已确认：

- `k` 恒为 128 字节 → RSA-1024（APK 里提取到 6 个公钥，其中 2 个 1024 位）
- `d` 为 Base64 的 AES 密文；具体模式（CBC/ECB/GCM）与 `h` 的算法（`md5(d+k)` 等 50 种组合）**均未命中**
- 无签名的裸请求返回 `HTTP 200` + 空 body（网关层直接吞掉，不返回错误 JSON）
- `t` 字段恒为 `"0"`，不是时间戳

结论：直接伪造上传需要还原 `headerSign` 的签名算法；本项目的最终路线**不碰协议**，让 App 自己生成并签名。`experimental/protocol/` 提供的是抓包、整理与模板替换工具，签名部分仍是占位实现。

对业务接口的观察（抓包明文部分已用系统 CA 解开）：

- 请求体里包含大量与跑步语义相关的字段（`runData` / `fixedPointJson` 等）
- 服务端把校验规则下发到 App 本地并缓存（见下节）

---

## 3. 本地存储

### 3.1 MMKV

`/data/data/run.xbud.android/files/mmkv/mmkv.default` 是明文可读的（root 下）。关键键：

- `sp_run_rule`：服务端下发的跑步规则（见 GUIDE.md 第 6 节）
- `sp_geo_fence`：校区围栏多边形
- `sp_key_share_data`：最近一次结算 / 分享的数据
- 登录态（含 token、uid 等；本仓库不读取也不记录）

### 3.2 围栏（示例为虚构占位坐标）

App 本地 `mmkv` 里 `sp_geo_fence` 的结构如下（**下面是虚构示例，不是任何真实校区**）：

```json
{"geoFences":[
  {"name":"示例田径场","points":[
    {"lat":30.000918,"lng":120.001123},
    {"lat":29.998690,"lng":120.000312},
    {"lat":29.999082,"lng":119.998877},
    {"lat":30.001310,"lng":119.999688}]}
]}
```

示例围栏：边长约 260m × 145m，长轴约北偏东 17.5°，中心 (30.000000, 120.000000)。
真实数据请在你自己的设备上读取 `mmkv.default` 后写入本地 `config.json`，不要提交到公开仓库。

### 3.3 打卡点（示例，虚构占位坐标）

| 打卡点 | 纬度 | 经度 | pid |
|---|---|---|---|
| 示例1号点 | 30.000480 | 120.000284 | 10001 |
| 示例2号点 | 29.999916 | 120.000339 | 10002 |
| 示例3号点 | 29.999468 | 119.999925 | 10003 |
| 示例4号点 | 29.999755 | 119.999615 | 10004 |
| 示例5号点 | 30.000381 | 119.999837 | 10005 |

### 3.4 高德定位缓存

`/data/data/run.xbud.android/shared_prefs/map_location.xml`：

```xml
<?xml version='1.0' encoding='utf-8' standalone='yes' ?>
<map>
    <string name="gLat">29.9999160</string>
    <string name="gLon">120.0003390</string>
</map>
```

App 启动时若高德还没定位成功，会用这个缓存判围栏。高德网络定位常常把它改成围栏外的值，所以必须封掉 `apilocate.amap.com`、`restsdk.amap.com`、`mobile.amap.com`、`a.amap.com`。

### 3.5 坐标系

实测：`MuMuManager tool location` 写入的经纬度与 App 地图/服务端记录**一致**，不需要 GCJ-02 ↔ WGS-84 补偿：写入某个固定点后，地图标记正好落在该固定点上。

---

## 4. 结论

1. 服务端认可一次学分跑依赖四个可观测维度：定位轨迹（围栏/打卡点）、里程/配速、步频、时间窗口。
2. 前三项都可以在**设备本地**被 App 以"真实数据"的方式计算出来（通过 HAL 定位 + HAL 传感器注入），App 自己完成签名上传；时间窗口由服务端判定。
3. 抓包侧观察到的 `headerSign` 双层加密仍然没有还原，但这对最终方案没有影响。
