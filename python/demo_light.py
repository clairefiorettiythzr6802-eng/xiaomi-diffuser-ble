#!/usr/bin/env python3
"""Demo: read and write only the ambient light (siid 3) of an XW002.

Nothing in this script touches siid 2 or siid 4, so it never starts
fragrance output.

  export MIOT_ADDR="<BLE_ADDRESS_OR_UUID>"
  export MIOT_LTMK_FILE="$HOME/.config/xiaomi-diffuser/ltmk.txt"
  python3 demo_light.py
"""

from __future__ import annotations

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from miot_ble_specv2 import Client


async def main() -> None:
    address = os.environ.get("MIOT_ADDR")
    key_file = os.environ.get(
        "MIOT_LTMK_FILE", os.path.expanduser("~/.config/xiaomi-diffuser/ltmk.txt")
    )
    if not address:
        sys.exit("缺少 MIOT_ADDR")
    with open(key_file, encoding="utf-8") as handle:
        ltmk = bytes.fromhex(handle.read().strip())

    client = Client(address, ltmk)
    client.log = lambda *a, **k: None
    await client.connect()

    async def one(label: str, packet: bytes, cnt: int, wait: float = 1.8) -> None:
        start = len(client.raw)
        await client.send(packet, cnt)
        await asyncio.sleep(wait)
        print("== %s ==" % label)
        for raw in client.raw[start:]:
            try:
                print("   ", client.parse(client.dec_frame(raw)[1]))
            except Exception:  # noqa: BLE001 - demo script
                pass

    await one("read (3,1)", client.get_pkt(0x7201, [(3, 1)]), 1)
    await one("read (3,2)", client.get_pkt(0x7202, [(3, 2)]), 2)
    await one(
        "write brightness (3,2) uint8=60",
        client.set_pkt(0x7203, [(3, 2, 0x1001, b"\x3c")]),
        3,
    )
    await one("read (3,2)", client.get_pkt(0x7204, [(3, 2)]), 4)
    await one("light off (3,1) bool=0", client.set_pkt(0x7205, [(3, 1, 0x0001, b"\x00")]), 5)
    await one("read (3,1)", client.get_pkt(0x7206, [(3, 1)]), 6)
    await client.close()


if __name__ == "__main__":
    asyncio.run(main())
