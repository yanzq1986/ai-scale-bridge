# -*- coding: utf-8 -*-
"""电子秤诊断：扫描串口 + 波特率组合，找出真正能读到重量的配置。

用法：scale_test.bat
      运行前请先把商品放在秤上，并全程保持。
      工具会打印每个组合收到的原始数据，便于判断是波特率不对、
      协议不匹配，还是秤根本没有发送数据。
"""
import os
import re
import sys
import time

import serial
from serial.tools import list_ports

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

import ai_bridge  # noqa: E402

# 常见电子秤波特率
BAUD_LIST = [9600, 4800, 19200, 115200]

# 部分秤不会主动发送，需要收到指令才开始输出，这里试几种常见唤醒字节
WAKE_BYTES = [b"\x05", b"W", b"R"]


def parse_weight(text):
    match = re.search(ai_bridge.SCALE_REGEX, text)
    if not match:
        return None
    try:
        weight = float(match.group(1))
    except ValueError:
        return None
    if ai_bridge.SCALE_UNIT.strip().upper() == "G":
        weight /= 1000.0
    return weight


def try_read(device, baud, passive_seconds=1.5):
    """先被动读，收不到数据再尝试发送唤醒指令。返回诊断结果字典。"""
    result = {"baud": baud, "frames": 0, "samples": [],
              "weight": None, "parsed": False, "open_error": ""}
    try:
        ser = serial.Serial(
            port=device,
            baudrate=baud,
            bytesize=ai_bridge.SCALE_BYTESIZE,
            parity=ai_bridge._to_serial_parity(ai_bridge.SCALE_PARITY),
            stopbits=ai_bridge.SCALE_STOPBITS,
            timeout=0.3,
        )
    except Exception as ex:
        result["open_error"] = str(ex)
        return result

    try:
        def handle(raw):
            text = "".join(chr(b) for b in raw if b >= 32 or b == 9).strip()
            if not text:
                return
            result["frames"] += 1
            if len(result["samples"]) < 3:
                result["samples"].append(text[:60])
            weight = parse_weight(text)
            if weight is not None:
                result["weight"] = weight
                result["parsed"] = True

        def pump(seconds):
            # 与收银端 ScaleService 一致：非阻塞取字节，按 \r \n ETX 切帧
            deadline = time.time() + seconds
            buf = bytearray()
            while time.time() < deadline:
                pending = ser.in_waiting
                if not pending:
                    time.sleep(0.05)
                    continue
                buf.extend(ser.read(pending))
                while True:
                    index = -1
                    for i, b in enumerate(buf):
                        if b in (13, 10, 3):
                            index = i
                            break
                    if index < 0:
                        break
                    handle(bytes(buf[:index]))
                    del buf[:index + 1]
                # 有些秤不发终止符，攒够长度就当一帧
                if len(buf) >= 40:
                    handle(bytes(buf))
                    del buf[:]
            if buf:
                handle(bytes(buf))

        pump(passive_seconds)
        if result["frames"] == 0:
            # 被动收不到，主动发唤醒字节再试
            for wake in WAKE_BYTES:
                try:
                    ser.write(wake)
                    ser.flush()
                except Exception:
                    break
                pump(0.8)
                if result["frames"] > 0:
                    break
    finally:
        try:
            ser.close()
        except Exception:
            pass
    return result


def main():
    print("当前配置：端口=%s  波特率=%d  单位=%s"
          % (ai_bridge.SCALE_PORT, ai_bridge.SCALE_BAUD, ai_bridge.SCALE_UNIT))
    print("解析正则：%s" % ai_bridge.SCALE_REGEX)
    print()
    print(">>> 请先把商品放在秤上，并保持到扫描结束 <<<")
    print()

    ports = sorted(list(list_ports.comports()), key=lambda p: p.device)
    if not ports:
        print("系统没有检测到任何串口。")
        print("请检查：USB 转串口线是否插好、驱动是否正常（设备管理器 -> 端口）")
        return 1

    print("检测到 %d 个串口：" % len(ports))
    for p in ports:
        print("  %-8s %s" % (p.device, p.description or ""))
    print()

    # 配置端口优先，避免在无关端口上浪费时间
    devices = [p.device for p in ports]
    if ai_bridge.SCALE_PORT in devices:
        devices.remove(ai_bridge.SCALE_PORT)
        devices.insert(0, ai_bridge.SCALE_PORT)

    good = []
    for device in devices:
        print("=== 扫描 %s ===" % device)
        for baud in BAUD_LIST:
            r = try_read(device, baud)
            if r["open_error"]:
                print("  %-6d 打不开：%s" % (baud, r["open_error"]))
                continue
            if r["frames"] == 0:
                print("  %-6d 无任何数据" % baud)
                continue
            sample = r["samples"][0] if r["samples"] else ""
            if r["parsed"]:
                print("  %-6d 收到 %d 帧  重量=%.3fkg  原始=%r"
                      % (baud, r["frames"], r["weight"], sample))
                good.append((device, baud, r["weight"]))
            else:
                print("  %-6d 收到 %d 帧但解析不出数字  原始=%r"
                      % (baud, r["frames"], sample))
        print()

    if good:
        device, baud, weight = good[0]
        print("找到可用配置：%s @ %d，当前读到重量 %.3f kg" % (device, baud, weight))
        print()
        print("设置方式（任选一种）：")
        print("  1) 改 ai_bridge.py 顶部 SCALE_PORT / SCALE_BAUD")
        print("  2) set AI_BRIDGE_SCALE_PORT=%s" % device)
        print("     set AI_BRIDGE_SCALE_BAUD=%d" % baud)
        print("     start.bat")
        if abs(weight) < 0.001:
            print()
            print("注意：读到的重量是 0。如果你确实放了商品，说明秤没有归零或未校准。")
        return 0

    print("没有找到能解析出重量的组合。请按以下顺序排查：")
    print("  1. 秤是否开机、是否设置为「连续发送」模式（有些秤默认只在按打印键时发送）")
    print("  2. 换一根 USB 转串口线，或换一个 USB 口")
    print("  3. 确认秤的通信参数（波特率/数据位/校验位），必要时调整 SCALE_PARITY")
    print("  4. 若上面显示「收到 N 帧但解析不出数字」，把原始数据发回来，")
    print("     说明协议格式特殊，需要调整 SCALE_REGEX")
    return 1


if __name__ == "__main__":
    sys.exit(main())
