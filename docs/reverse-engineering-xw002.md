# 小米米家智能香氛机 XW002：BLE 接入逆向与调用方法

本文是一份可公开发布的“方法总结”，不是内部调试日志。所有设备标识、密钥、账号会话、局域网地址和 MQTT 凭据都应使用占位符。

目标设备：米家智能香氛机，型号 `xiaomi.diffuser.xw002`，MIoT BLE Spec-v2。

## 1. 结论摘要

这台设备在米家云端可能被标记为 BLE Mesh，但它同时提供小米标准的 **MIoT BLE 点对点 GATT 服务**。手机米家 App 控制这台设备时，并不需要先接入 Mesh 网关，而是直接走 BLE GATT：

```mermaid
flowchart LR
  A[Home Assistant] -->|MQTT Discovery + 命令| B[BLE 桥接进程]
  B -->|Bluetooth GATT| C[Xiaomi MIoT BLE 服务]
  C -->|登录 / AES-CCM| D[香氛机 XW002]
  D -->|属性上报| C
```

已经验证打通的链路：

| 环节 | 结果 |
| --- | --- |
| GATT 发现 | 识别 `0xFE95` 小米 MIoT 服务 |
| MCU / MTU 协商 | 双向完成 |
| 安全芯片登录 | `0x50` 请求，ECDH + HKDF + AES-CCM 证明，设备返回 `0x51` |
| 数据通道 | AES-CCM 会话帧，收发计数独立 |
| MIoT 属性读写 | `GetProperty` / `SetProperty` / `PropertyChanged` 闭环 |
| Home Assistant | 通过 MQTT Discovery 生成实体 |

当前设备实际使用的不是老一代 `RC4 + token` 登录，而是 `BleMeshLoginConnector` 安全芯片登录。`askbluetoothkey` 和云端设备列表里的旧 `token` 不是这条通道的密钥。

## 2. 逆向方法总览

### 2.1 先确认承载层，不先做 Mesh

顺序很重要：

1. 用手机米家 App 确认设备可以正常连接。
2. 用 BLE 扫描工具查看设备广播和 GATT 服务。
3. 连接后枚举服务、特征和属性。
4. 确认是否有小米标准 `0xFE95` 服务。
5. 若存在 `0xFE95`，优先验证 MIoT BLE 点对点通道。

这台设备没有标准 Mesh Proxy 服务 `0x1828`，因此“先拿 Mesh NetKey/AppKey 再控制”并不是最短路径。

### 2.2 GATT 映射

在 MIoT BLE 服务下，最终确认的通道是：

| 特征 | 用途 |
| --- | --- |
| `0x0004` | 固件版本，只读 |
| `0x0010` | 控制通道：`A4`、登录请求、登录结果 |
| `0x0016` | 认证数据通道：CTR 包、ECDH 公钥、登录证明 |
| `0x001a` | 数据通道：App -> 设备 命令 |
| `0x001b` | 数据通道：设备 -> App 推送，并接收 ACK |
| `0x001c` | MCU 信息交换 |

不同型号不一定使用相同特征号。老设备常用 `0x0019` 作为认证通道；这台 XW002 使用 `0x0016`。

### 2.3 安卓 HCI 抓包

Android 开发者选项可以启用蓝牙 HCI snoop log。日志不一定能直接读取，因为文件在受保护目录。可复现方法是：

```bash
adb -s <PHONE_SERIAL_OR_ADDRESS> bugreport /tmp/bugreport-dir
unzip -o -j /tmp/bugreport-dir/*.zip \
  "FS/data/misc/bluetooth/logs/BT_HCI_*" -d /tmp/bt
```

生成的 `.cfa` 文件是标准 btsnoop，可用 Wireshark、btmon 或自写 ATT 解析器分析。重点是把手柄号和 GATT 特征号对应起来，再按时间顺序还原：

```text
MCU 信息交换
-> A4 / MNG 协商
-> 登录请求
-> CTR 包 id=3：应用公钥
-> 设备公钥
-> CTR 包 id=5：登录证明
-> 0x51 登录成功
-> F0 协议版本交换
-> 0x001a / 0x001b 数据通道
```

### 2.4 APK 反编译

使用 jadx 或同类工具反编译米家 APK，按以下关键词定位：

```text
securitychipauth
BleMeshLoginConnector
query_dev
channel
BLECipher
MIoT BLE
```

关注点不是“抄 App”，而是确认三件事：

1. 登录请求命令字是什么。
2. 密钥来自哪个云端接口。
3. 数据通道使用什么密码学参数和帧布局。

### 2.5 云端取 LTMK

安全芯片登录需要 32 字节长期密钥 `gatt_ltmk`。该字段来自已登录的小米云会话：

```http
POST https://api.io.mi.com/app/v2/blemesh/query_dev
Content-Type: application/x-www-form-urlencoded

did=<DEVICE_DID>
```

响应中关注：

```json
{
  "code": 0,
  "result": {
    "did": "<DEVICE_DID>",
    "gatt_ltmk": "<GATT_LTMK_HEX>"
  }
}
```

注意：

- 这是米家原版签名 API，不是 OAuth 网关。
- `gatt_ltmk` 长期有效，但必须放在仓库外，权限设为 600。
- `/share/askbluetoothkey` 返回的 key 不是这条通道的密钥。
- 云端设备列表里的旧 `token` 也不是这条通道的密钥。

### 2.6 协议实现和回归验证

实现顺序建议：

1. 先跑通 MCU 信息交换和 MTU 协商。
2. 再实现 `0x50` 登录请求和 CTR 公钥交换。
3. 用 ECDH + HKDF 推导 64 字节会话密钥。
4. 用 AES-CCM 构造登录证明。
5. 登录成功后立刻发 F0 协议版本交换。
6. 最后接入数据通道和 MIoT 报文。

验证标准不要只看“有回包”，而要看：

- 登录状态是 `0x51`，不是 `0x52`。
- `GetProperty` 能读回已知属性。
- `SetProperty` 返回 `code=0`。
- 设备随后推送一致的 `PropertyChanged`。
- 断开重连后仍能重新登录和读写。

## 3. 登录协议细节

### 3.1 登录请求

向控制特征写：

```text
50 00 00 00
```

设备成功时通过控制通道返回：

```text
51 00 00 00
```

失败为：

```text
52 00 00 00
```

### 3.2 密钥推导

使用 P-256 临时密钥：

```text
shared = ECDH(device_public_key, local_private_key)
ikm    = shared[0:32] || gatt_ltmk[32]
okm    = HKDF-SHA256(
           ikm,
           salt="miot-mesh-login-salt",
           info="miot-mesh-login-info",
           length=64
         )
proof  = AES-CCM(
           key=okm[16:32],
           nonce=0x10..0x1B,
           plaintext=CRC32(device_public_key)[little-endian],
           tag_length=4
         )
```

应用公钥使用 P-256 非压缩点，但发送时去掉 `0x04` 前缀，只发送 64 字节 `X || Y`。

### 3.3 常见错误

以下做法在 XW002 上不正确：

- 使用 `20 00 00 00` 作为登录请求。
- 使用 `smartcfg-login-salt` 和 `smartcfg-login-info`。
- 使用 `/share/askbluetoothkey` 返回的 key。
- 使用云端设备列表里的旧 `token`。
- 把 32 字节 ECDH shared secret 之外的数据误当 LTMK。

## 4. 数据通道与帧

登录成功后，数据通道使用 64 字节 `okm`：

| 方向 | AES-CCM key | IV 前 4 字节 |
| --- | --- | --- |
| 设备 -> App | `okm[0:16]` | `okm[32:36]` |
| App -> 设备 | `okm[16:32]` | `okm[36:40]` |

Nonce：

```text
nonce = iv(4) || 00000000 || counter(2 LE) || roll(2 LE)
```

发送帧：

```text
1. 写 CTR 头: 00 00 00 00 01 00
2. 等设备返回: 00 00 01 01
3. 写数据帧: 01 00 || counter(2 LE) || ciphertext
4. 等设备返回: 00 00 01 00
```

接收帧：

```text
00 00 02 00 || counter(2 LE) || ciphertext
```

每收到一帧设备数据后，必须立即向数据推送特征回 ACK：

```text
00 00 03 00
```

两个容易踩的时序问题：

1. 登录成功后必须尽快发送 F0 协议交换，否则设备可能不再响应属性请求。
2. 收到设备推送后必须立即 ACK，否则后续属性请求可能超时。

## 5. MIoT Spec-v2 报文

数据通道内是 MIoT Spec-v2 报文：

```text
[u16 (2 << 12) | total_length][u16 tid][u8 opcode][body]
```

常用 opcode：

| opcode | 名称 | 方向 |
| --- | --- | --- |
| `0x00` | SetProperty | App -> 设备 |
| `0x01` | SetPropertyResp | 设备 -> App |
| `0x02` | GetProperty | App -> 设备 |
| `0x03` | GetPropertyResp | 设备 -> App |
| `0x04` | PropertyChanged | 设备 -> App |
| `0x05` | DoAction | App -> 设备 |
| `0x06` | DoActionResp | 设备 -> App |
| `0x07` | EventOccurred | 设备 -> App |
| `0xF0` | ProtocolExchange | 双向 |

类型编码：

```text
typelen = (type << 12) | value_byte_length
```

注意：`BOOL` 的类型号是 `0`，不是 `1`。写开关属性时要按官方 spec 的类型写。设备主动上报时可能用 `UINT8` 表示同一个布尔值，但写入时不能照抄上报类型。

## 6. 属性与安全边界

XW002 的主要属性：

| siid.piid | 含义 | 访问 |
| --- | --- | --- |
| `2.1` | 设备故障 | 只读 / 通知 |
| `2.2` | 香薰机开关 | 可读可写；测试期不应写 |
| `2.3` / `2.4` | 出香参数 | 可读可写；测试期不应写 |
| `3.1` | 氛围灯开关 | 可读可写 |
| `3.2` | 氛围灯亮度 | 可读可写 |
| `3.3` | 氛围灯颜色 | 可读可写，`uint32 = 0xRRGGBB` |
| `4.1` / `4.2` / `4.3` | 其他设置 | 可读可写；测试期不应写 |
| `4.aiid1` | 快速出香 | 动作 |
| `5.1` | 电量 | 只读 |
| `5.2` | 充电状态 | 只读 |

公开发布和联调时建议默认只写 `siid 3`，也就是氛围灯。涉及出香的动作应放到高阶功能里，并加二次确认。

## 7. 代码地图

| 文件 | 作用 |
| --- | --- |
| `python/channel.py` | MNG 协商 + CTR 包传输层 |
| `python/miot_ble_specv2.py` | 登录、AES-CCM 通道、MIoT Spec-v2 编解码 |
| `python/bridge.py` | BLE -> MQTT -> Home Assistant 桥接 |
| `python/demo_light.py` | 只操作氛围灯的演示脚本 |
| `python/status.py` | 桥接 / MQTT 状态查看 |
| `spec/spec-xiaomi-xw002.json` | 官方 MIoT spec 快照 |

通道层（`python/channel.py`）包含：

- `CH_CTRL = 0x0010`
- `CH_AUTH = 0x0016`
- MNG / CTR / ACK 包类型
- MTU 协商
- CTR 包分帧和收包日志

## 8. 复现步骤

以下命令使用占位符，实际凭据不要写入仓库：

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install bleak cryptography paho-mqtt

export DEVICE_ADDRESS="<BLE_ADDRESS_OR_UUID>"
export MIOT_LTMK_FILE="$HOME/.config/xiaomi-diffuser/ltmk.txt"
chmod 600 "$MIOT_LTMK_FILE"

python3 python/demo_light.py
```

桥接进程：

```bash
export MQTT_HOST="<MQTT_HOST>"
export MQTT_USER="<MQTT_USER>"
export MQTT_PASS="<MQTT_PASSWORD>"
python3 python/bridge.py
```

Home Assistant 侧只需要 MQTT 集成。桥接通过 MQTT Discovery 自动创建实体。

## 9. 已证实的限制

1. 设备通常同时只接受一个 BLE 连接。桥接占用时，米家 App 可能连不上。
2. 登录成功后必须做 F0 协议交换，且时机要快。
3. 收到设备推送后必须立即 ACK。
4. 写入类型必须按 spec 类型，不能照抄上报类型。
5. 旧 `RC4 + token` 通道不适用于本设备的当前固件路径。
6. Mac 上通过 launchd 或 TCC 受限进程使用蓝牙时，需要给正确的 `.app` 或宿主进程蓝牙权限。

## 10. 仓库脱敏约定

不要提交以下内容：

- 设备 DID、MAC、序列号、蓝牙地址或 UUID。
- `gatt_ltmk`、`device_key`、旧 `token`。
- 小米账号 `ssecurity`、`service_token`、`user_id`、cookie 或扫码会话。
- MQTT 用户名、密码、内网 IP、HA 地址。
- HCI 抓包、日志、数据库、SharedPreferences、APK 反编译产物。
- 米家 APK、厂商 `.so`、APK 签名 keystore、调试 APK。
- 包含真实值的截图。

建议加入 `.gitignore`：

```gitignore
.env
*.secret
*.key
*.cfa
*.apk
*.idsig
*.keystore
ltmk*.json
ha-session*.json
```

可公开的内容：

- 自己编写的协议实现和桥接代码。
- 公开的 MIoT spec 文件。
- 删除了设备标识和密钥的协议说明。
- 不包含抓包原文的逆向方法笔记。
- 使用占位符的复现步骤。

## 11. 合规说明

本项目只应针对自己拥有或明确获授权测试的设备。不要公开厂商 APK、私有库、账号凭据、设备密钥或他人的抓包。协议信息用于互操作性研究；发布者需要自行确认当地法律、平台条款和设备保修政策。
