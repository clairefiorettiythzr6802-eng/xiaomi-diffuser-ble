# 米家香氛机 xiaomi.diffuser.xw002 · MIoT BLE Spec-v2 协议（已实测打通）

状态（2026-09-17 深夜）：**读属性、写属性均已在真机验证闭环**。

| 环节 | 证据 |
| --- | --- |
| 登录（50 → ECDH → gatt_ltmk → 51） | 多次复现成功 |
| 协议版本交换 F0 | 设备回 `05 20 <tid> F0`（ver=2） |
| GetProperty | 返回 `GetPropertyResp`，读回 siid3 piid1/piid2、siid5 piid1 |
| SetProperty | `SetPropertyResp code=0`，设备随之推送 `PropertyChanged`，回读值一致 |
| 实测动作 | 开灯(3,1)=1 → 亮度(3,2)=60 → 关灯(3,1)=0，全部 code=0 并回读一致 |

实现：`python/miot_ble_specv2.py`（Python + bleak），演示：`python/demo_light.py`。

## 1. GATT 结构

服务 `0000fe95-0000-1000-8000-00805f9b34fb`：

| 特征 | value handle | 属性 | 用途 |
| --- | --- | --- | --- |
| 0x0004 | 0x0010 | read | 固件版本 |
| 0x0010 | 0x0015 | write/notify | 控制（A4、登录请求、登录结果） |
| 0x0016 | 0x0018 | write/notify | 认证数据通道（CTR/公钥/证明） |
| 0x001a | 0x0021 | write/notify | 数据通道上发 + 设备 ACK |
| 0x001b | 0x0024 | write/notify | 数据通道下发（设备推送）+ 回 ACK |
| 0x001c | 0x0027 | write/notify | MCU 信息交换 |

注意：`0x0015` 特征**不存在**，所以经典 RC4(token) 通道不用于本设备。

## 2. 登录

1. MCU 交换：向 0x001c 写 `00` / `08 01 00` / `03`，读回支持列表、SN、硬件版本。
2. 向 0x0010 写 `A4`，跑 MNG 协商（`00 00 04 …` / `00 00 05 …`，MTU 247 → dmtu 242）。
3. 向 0x0010 写 `50 00 00 00`。
4. CTR 包 id=3（`00 00 00 03 01 00`）→ 等 RCV_RDY(`00 00 01 01`) → 发帧 `01 00 ‖ 64B P-256 公钥(X‖Y，无 0x04)`。
5. 设备回单帧 `00 00 02 03 ‖ 64B 设备公钥`。

```
ikm  = ECDH_shared(X, 32B) ‖ gatt_ltmk(32B)
okm  = HKDF-SHA256(ikm, salt="miot-mesh-login-salt", info="miot-mesh-login-info", 64)
proof= AES-CCM(key=okm[16:32], nonce=0x10..0x1B, tag=4, plaintext=CRC32(设备公钥) LE)
```

6. CTR 包 id=5 → 发帧 `01 00 ‖ proof(8B)`；设备在 0x0010 回 `51 00 00 00`（成功）/ `52 00 00 00`（失败）。

`gatt_ltmk` 来自云端 `POST /v2/blemesh/query_dev {"did":…}` 的 `gatt_ltmk` 字段（32 字节 hex，长期有效）。
**注意**：云端设备列表里的 `token` 和 `/share/askbluetoothkey` 的 key **都不用于**这条通道。

## 3. 数据通道（AES-CCM，密钥 = 上面的 okm）

登录成功后 App 调用 `xv0.OoooOOo(mac, session_key)`（`session_key` 即 okm），数据通道即以此密钥工作。

| 方向 | key | IV（nonce 前 4 字节） |
| --- | --- | --- |
| 收（设备→App） | `okm[0:16]` | `okm[32:36]` |
| 发（App→设备） | `okm[16:32]` | `okm[36:40]` |

```
nonce(12) = IV(4) ‖ 00 00 00 00 ‖ counter(2, LE) ‖ roll(2, LE)
cipher    = AES-CCM(key, nonce, plaintext, tag=4)，无 AAD
```

`counter` 就是帧里明文携带的那 2 字节，收发各自独立计数，从 0 开始；`roll` 在 counter 符号位翻转时 +1（正常一直 0）。

## 4. 传输层帧封装

**收（设备→App）**：通知 `00 00 02 00 ‖ counter(2) ‖ ciphertext`，取 `counter` 与密文解密即可。

**发（App→设备）**：写 char 0x001a

```
1) 写 CTR 头 00 00 00 00 01 00
2) 等设备回 00 00 01 01 (RCV_RDY) —— 必须等到，且要立刻发
3) 写帧 01 00 ‖ counter(2) ‖ ciphertext
4) 设备回 00 00 01 00 (RCV_OK)
```

### 两条必须遵守的时序规则（踩过坑）

1. **登录成功后必须立刻（≈50 ms 内）做一次协议版本交换**：发 `[u16 0x2005][tid][F0]`（即明文 `05 20 xx xx F0`）。
   设备会回同样的 5 字节包（ver=2）。
   ✗ 晚发 1.2 s 发：设备只做通道层 ACK，spec 层完全不理你，之后所有请求都没响应。
2. **每收到一帧设备数据，必须立刻回 `00 00 03 00` 到 char 0x001b（ACK）**。
   ✗ 不回 ACK：设备后续不再回应任何属性请求（但通道层仍 ACK）。

另外：等 RCV_RDY 时不要复用旧通知；迟到的帧会被设备丢弃并回 `00 00 01 05 <seq>`（缺帧重传请求）。

## 5. 报文格式（spec v2）

```
[u16 (2 << 12) | 总长度][u16 tid][u8 opcode][body]
```

| opcode | 名称 | 方向 | body |
| --- | --- | --- | --- |
| 0x00 | SetProperty | App→设备 | `count(1) + [siid(1)+piid(2)+typelen(2)+value]×count` |
| 0x01 | SetPropertyResp | 设备→App | `count(1) + [siid(1)+piid(2)+code(2)]×count` |
| 0x02 | GetProperty | App→设备 | `count(1) + [siid(1)+piid(2)]×count` |
| 0x03 | GetPropertyResp | 设备→App | `count(1) + [siid(1)+piid(2)+status(2) [+typelen(2)+value 当 status=0]]×count` |
| 0x04 | PropertyChanged | 设备→App | `count(1) + [siid(1)+piid(2)+typelen(2)+value]×count` |
| 0x05 | DoAction | App→设备 | `siid(1)+aiid(1)+count(1) + [aiid(2)+typelen(2)+value]×count` |
| 0x06 | DoActionResp | 设备→App | 见 `_m_j/lw3.java` |
| 0x07 | EventOccured | 设备→App | `siid(1)+eiid(2)+count(1)+[…]` |
| 0xF0 | ProtocolExchange | both | 空（5 字节包） |

`typelen = (type << 12) | valueByteLength`；value 为小端。

类型枚举（`SpecValueType`，**0 是 BOOL，不是 1**）：

| 值 | 类型 | 字节 |
| --- | --- | --- |
| 0 | BOOL | 1 |
| 1 | UINT8 | 1 |
| 2 | INT8 | 1 |
| 3 | UINT16 | 2 |
| 4 | INT16 | 2 |
| 5 | UINT32 | 4 |
| 6 | INT32 | 4 |
| 7 | UINT64 | 8 |
| 8 | INT64 | 8 |
| 9 | FLOAT | 4 |
| 10 | STRING | 变长 |

**写入类型必须按 spec 类型**：开关类属性（如 siid3 piid1）要用 **BOOL(type=0)**；用 UINT8(type=1) 写会被拒并返回 `code=0xF05B`。
设备*上报*这些属性时用的是 UINT8(type=1)，别被它带偏。

## 6. 实测记录（原始明文）

```
F0      : 05200100f0
上报    : 0c200a500401020200011000      → (2,2)=0      香薰机开关=关
         0c200b500401020300011002      → (2,3)=2
         0c200c500401020400011014      → (2,4)=20
         0c2002000401030100011000      → (3,1)=0      氛围灯=关
         0c2003000401050100011041      → (5,1)=0x41   电量 65
         0c2004000401030200011028      → (3,2)=0x28   亮度 40
读(3,2) : 0e20026003010302000000011028
写(3,1)=1(BOOL) → 0b20..01010301000000  (code=0) + 上报 (3,1)=1
写(3,1)=1(UINT8)→ 0b20..01010301005bf0  (code=0xF05B，被拒)
写(3,2)=60(UINT8)→ 0b20..01010302000000 (code=0) + 上报 (3,2)=60
```

观察到的属性（读/上报值）：

| siid.piid | 含义（按米家云端 spec） | 观察值 |
| --- | --- | --- |
| 2.2 | 香薰机开关 | 0（关）**禁止写** |
| 2.3 / 2.4 | 香薰机相关设置 | 2 / 20 **禁止写** |
| 3.1 | 氛围灯开关（BOOL，可写） | 0/1 |
| 3.2 | 氛围灯亮度（UINT8，可写） | 40/60/90 |
| 3.3 | 氛围灯颜色（UINT32） | 0xb390f250 |
| 4.1 / 4.2 / 4.3 | 其他设置 **禁止写**（含出香相关） | 0 / 0 / 0 |
| 5.1 / 5.2 | 电量 / 充电状态 | 65 / 2 |

### 6.1 官方 spec（权威）

`urn:miot-spec-v2:device:diffuser:0000A01E:xiaomi-xw002:2:0000C82B`（存档 `spec-xiaomi-xw002.json`）：

| siid.piid | 名称 | 类型 | 权限 |
| --- | --- | --- | --- |
| 2.1 | Device Fault | bool | read,notify |
| 2.2 | Switch Status（香薰机） | bool | read,**write**,notify |
| 2.3 / 2.4 | Fragrance Out Time ×2 | uint8 | read,**write**,notify |
| 3.1 | Ambient Light Switch | bool | read,**write**,notify |
| 3.2 | Ambient Light Brightness | uint8 | read,**write**,notify |
| 3.3 | Ambient Light Color | uint32 | read,**write**,notify |
| 4.1 / 4.2 / 4.3 | other（4.3 = light-auto-off） | bool | read,**write**,notify |
| 4.aiid 1 | fragrance-delivery（动作） | — | 执行类 |
| 5.1 / 5.2 | Battery Level / Charging State | uint8 | read,notify |

颜色编码由设备实测确认：上报值 `0x00B390F2` = `RGB(179,144,242)`，即 **uint32 = 0xRRGGBB**。
写颜色用 `typelen = (5<<12)|4 = 0x5004` + 4 字节小端值；实测写 `0xFF0000` 返回 `code=0`，
回读/推送均为 255,0,0，再写回原色也 `code=0`。

## 7. 建议的安全边界

如果只是验证连接和协议链路，建议**只操作 siid 3（氛围灯）**，不要写 siid 2 的
香薰机开关 / 出香参数，也不要执行 siid 4 的快速出香动作。

本文提供的 Python 客户端只实现了链路和通用报文，具体写哪些属性由调用方决定。

## 8. 复现

```bash
# 1) 取 gatt_ltmk（一次性，长期有效），写入仓库外文件
#    POST https://api.io.mi.com/app/v2/blemesh/query_dev {"did":"<DEVICE_DID>"} → result.gatt_ltmk
mkdir -p ~/.config/xiaomi-diffuser
echo <GATT_LTMK_HEX> > ~/.config/xiaomi-diffuser/ltmk.txt
chmod 600 ~/.config/xiaomi-diffuser/ltmk.txt

# 2) 跑演示（读值 → 开灯 → 调亮度 → 关灯）
export MIOT_ADDR="<BLE_ADDRESS_OR_UUID>"
python3 python/demo_light.py
```

依赖：`bleak`（CoreBluetooth）、`cryptography`。测试期间需保证设备没被米家 App 占用（同一时间只接受一个连接）。

## 9. 接入 Home Assistant（可选）

`python/bridge.py` 在真机上验证过这条链路：

```
HA ⇄ MQTT(<MQTT_HOST>:1883) ⇄ bridge.py ⇄ BLE ⇄ 香氛机
```

HA 里自动出现（MQTT Discovery）：

| 实体 | 说明 |
| --- | --- |
| `light.diffuser_ambient` | 氛围灯 on/off + 亮度 0-100（只写 siid 3） |
| `sensor.diffuser_battery` | 电量 %（只读） |
| `binary_sensor.diffuser_fragrance` | 香薰机开关状态（只读，不发指令） |

实测：`ambient/set ON` → 灯亮（code=0）；`brightness/set 35` → 回读 35；`ambient/set OFF` → 灯灭。

宿主选择上，桌面系统（macOS / Linux / Windows）都可以运行 Python 版本；如果要用手机做宿主，
需要写原生 Android App（`BluetoothGatt` + 前台服务），协议部分可直接复用
`python/miot_ble_specv2.py` 里的登录、加密和报文逻辑。
