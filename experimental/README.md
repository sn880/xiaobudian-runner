# experimental —— 研究性工具（非主路线）

主路线（README / docs/GUIDE.md）是 **MuMu 12 + HAL 定位 + HAL 传感器注入 + App 自签上传**，已实测通过。
这个目录是研究过程中留下的工具，**未纳入主流程，也不保证可用**，保留下来供学习与二次开发。

## xbd_runner.py

独立的路线生成器：支持 `track / oval / line` 形状，生成带时间戳、速度、步数、步频、GPX 的完整数据。

```bash
python experimental/xbd_runner.py gen --dist 2400 --pace 360 --spm 175 -o out/track.json
python experimental/xbd_runner.py show -i out/track.json
python experimental/xbd_runner.py plot -i out/track.json -o out/preview.png   # 需要 Pillow
python experimental/xbd_runner.py export -i out/track.json --gpx out/track.gpx --xbd out/xbd.json
```

`play` 子命令依赖的旧后端已移除；请使用根目录的 `driver_smooth.py` 驱动 MuMu 定位。
它的坐标常量是内置的虚构示例占位坐标，换校区需自行修改（不要把真实校区坐标提交到公开仓库）。

## protocol/

基于抓包与模板替换的协议研究工具：

| 文件 | 作用 |
|---|---|
| `mitm_dump.py` | mitmproxy 插件：把请求/响应连同 body 落盘到 `captures/` |
| `hook_sign.js` | Frida：绕 SSL Pinning、打印签名调用（小步点带易盾，实测会被检测，不建议在主力环境用） |
| `rpc_sign.py` | Frida RPC：让 App 自己的签名函数对指定参数签名 |
| `extract_record.py` | 从抓包 JSON 中提取真实跑步轨迹 |
| `to_credit.py` | 把休闲跑轨迹字段替换进学分跑模板 |
| `upload.py` | 拼 body、按示例算法签名并 POST（URL/header/字段名/CONFIG 均为占位） |
| `xbud_crypto.py` | 报文候选封装（AES / RSA）与探针 |

现状：

- 抓包侧确认 `headerSign = {d,h,k,p,t}`（AES 密文 + RSA-1024 包裹的 AES key + 32 位 hex），但 `h` 的具体算法与 AES 模式**未还原**，裸请求会被网关返回 `200` + 空 body。
- 因此纯协议伪造的路线**走不通**；最终可行的是主路线（让 App 自己生成和签名）。
- 运行这些工具需要：`pip install cryptography`、`frida-tools`、`mitmproxy`，以及一份自己的抓包数据（本仓库不包含）。

## 免责

这些工具仅用于学习协议、加密与移动端安全。请遵守所在学校和平台的规定。
