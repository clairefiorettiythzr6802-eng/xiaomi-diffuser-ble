#!/usr/bin/env python3
"""一条命令看香氛机桥接的当前状态：进程 / 日志 / MQTT 实时值。"""
from __future__ import annotations

import os, subprocess, sys, time
try:
    import paho.mqtt.client as mqtt
except ImportError:
    sys.exit("需要 paho-mqtt：pip install paho-mqtt")

HOST = os.environ.get("MQTT_HOST")
USER = os.environ.get("MQTT_USER", "")
PASS = os.environ.get("MQTT_PASS", "")
PREFIX = os.environ.get("MQTT_PREFIX", "diffuser_ble")
LOG = os.path.join(
    os.environ.get("DIFFUSER_LOG_DIR", os.path.expanduser("~/Library/Logs")),
    "diffuser-ble.log",
)

if not HOST:
    sys.exit("缺少 MQTT_HOST")

print("=== 桥接进程 ===")
out = subprocess.run(["pgrep", "-fl", "bridge.py"], capture_output=True, text=True).stdout.strip()
print(out if out else "未运行（启动：python3 start_detached.py）")

print("\n=== 日志尾部 ===")
if os.path.exists(LOG):
    print("\n".join(open(LOG).read().splitlines()[-6:]))

print("\n=== MQTT 实时值 ===")
got = {}


def on_connect(c, u, f, rc):
    c.subscribe(PREFIX + "/#")


def on_message(c, u, msg):
    got[msg.topic] = msg.payload.decode(errors="replace")


c = mqtt.Client(client_id="status_%d" % int(time.time()))
if USER or PASS:
    c.username_pw_set(USER, PASS)
c.on_connect = on_connect
c.on_message = on_message
c.connect(HOST, int(os.environ.get("MQTT_PORT", "1883")), 30)
c.loop_start()
time.sleep(4)
c.loop_stop()
c.disconnect()
for k in sorted(got):
    print("%-42s %s" % (k, got[k]))
if not got:
    print("(没收到任何消息：检查 MQTT_HOST / 账号密码)")
