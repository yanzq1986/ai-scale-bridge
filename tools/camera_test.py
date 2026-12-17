# -*- coding: utf-8 -*-
"""摄像头检测：逐个测试索引，列出可用摄像头并各存一张截图。

用法：camera_test.bat

截图保存在 logs\camera_<索引>.jpg，打开看一眼就知道哪一个是正对秤盘的。
确认索引后有两种指定方式：
    start.bat --camera 1
    set AI_BRIDGE_CAMERA=1  然后 start.bat
"""
import os
import sys

import cv2

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)
sys.path.insert(0, os.path.join(BASE_DIR, "PaddleClas"))

import ai_bridge  # noqa: E402


def save_image(path, frame):
    ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    if ok:
        buf.tofile(path)
        return True
    return False


def main():
    print("开始检测摄像头，最多测试 6 个索引···\n")
    usable = []

    for i in range(6):
        cap = None
        try:
            cap = ai_bridge.open_camera(i)
            if not cap.isOpened():
                print("索引 %d：无法打开" % i)
                continue

            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            ok, frame = cap.read()
            if not ok or frame is None:
                print("索引 %d：能打开但读不到画面（可能被其它程序占用）" % i)
                continue

            log_dir = os.path.join(BASE_DIR, "logs")
            os.makedirs(log_dir, exist_ok=True)
            path = os.path.join(log_dir, "camera_%d.jpg" % i)
            save_image(path, frame)
            print("索引 %d：可用  %dx%d  截图 -> logs\\camera_%d.jpg" % (i, width, height, i))
            usable.append(i)
        except Exception as ex:
            print("索引 %d：异常 %s" % (i, ex))
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass

    print()
    if not usable:
        print("没有检测到可用摄像头，请检查：")
        print("  1. 摄像头是否插好、驱动是否正常（设备管理器 -> 图像设备）")
        print("  2. 是否被其它程序占用（收银软件自带预览、会议软件、AI 识别工具等）")
        print("  3. Windows 7 需要已安装摄像头驱动，部分免驱摄像头不支持")
        return 1

    indexes = ", ".join(str(i) for i in usable)
    print("可用索引：%s" % indexes)
    print("截图已存到 logs 目录，打开确认哪个正对秤盘。")
    print("指定方式：start.bat --camera %d" % usable[0])
    print("      或：set AI_BRIDGE_CAMERA=%d  然后 start.bat" % usable[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
