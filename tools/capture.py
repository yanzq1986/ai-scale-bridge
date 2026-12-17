# -*- coding: utf-8 -*-
"""样张采集工具：摄像头预览 + 按商品 PLU 拍照入库。

用法：
    capture.bat                      启动，窗口内直接敲数字作为 PLU
    capture.bat --plu 1001001        预设 PLU，连续按空格拍照
    capture.bat --recognize          额外加载模型，按 V 键试识别当前画面

操作：
    数字键   输入商品 PLU
    退格     删除一位
    C        清空 PLU
    空格     拍照，保存到 gallery\<PLU>\
    V        试识别当前画面（需 --recognize，且已建过库）
    ESC      退出

每个商品建议拍 3~5 张：正面、侧面、不同摆放角度，尽量在真实收银台灯光下拍。
拍完运行 rebuild_index.bat 重建特征库，然后重启 start.bat。
"""
import argparse
import os
import sys
import time

import cv2

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)
sys.path.insert(0, os.path.join(BASE_DIR, "PaddleClas"))

import ai_bridge  # noqa: E402

GALLERY = os.path.join(BASE_DIR, "gallery")
IMG_EXT = (".jpg", ".jpeg", ".png", ".bmp")


def next_index(folder):
    """返回该商品目录下已有的图片数量，用于生成递增文件名。"""
    if not os.path.isdir(folder):
        return 1
    return len([f for f in os.listdir(folder) if f.lower().endswith(IMG_EXT)]) + 1


def save_image(frame, plu, quality=95):
    folder = os.path.join(GALLERY, plu)
    os.makedirs(folder, exist_ok=True)
    name = "%02d_%s.jpg" % (next_index(folder), time.strftime("%H%M%S"))
    path = os.path.join(folder, name)
    # 用 imencode 落盘，避免 OpenCV 在中文路径下的写入问题
    ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        return None
    buf.tofile(path)
    return path


def put_text(img, text, org, scale=0.9, color=(0, 0, 255), thick=2):
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), thick + 2, cv2.LINE_AA)
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, color, thick, cv2.LINE_AA)


def main():
    parser = argparse.ArgumentParser(description="商品样张采集")
    parser.add_argument("--plu", default="", help="预设商品 PLU")
    parser.add_argument("--camera", type=int, default=ai_bridge.CAMERA_INDEX)
    parser.add_argument("--recognize", action="store_true", help="加载模型，支持按 V 试识别")
    args = parser.parse_args()

    cap = ai_bridge.open_camera(args.camera)
    if not cap.isOpened():
        print("摄像头打开失败：索引 %d" % args.camera)
        print("请先运行 camera_test.bat 查看可用索引，再用 --camera N 指定，")
        print("或设置环境变量 AI_BRIDGE_CAMERA=N。")
        return 1
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, ai_bridge.CAMERA_WIDTH)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, ai_bridge.CAMERA_HEIGHT)

    recognizer = None
    if args.recognize:
        print("正在加载识别模型，请稍候···")
        recognizer = ai_bridge.AiRecognizer()
        if not recognizer.enabled:
            print("模型未就绪（可先采集样张，建库后再用）：%s" % recognizer.load_error)

    plu = args.plu
    saved = 0
    tip = ""
    tip_until = 0.0
    print("采集窗口已启动。数字键输入 PLU，空格拍照，ESC 退出。")

    while True:
        ok, frame = cap.read()
        if not ok:
            print("读取摄像头画面失败：索引 %d" % args.camera)
            print("常见原因：索引不对、摄像头被其它程序占用、分辨率不被支持")
            print("可先运行 camera_test.bat 检查。")
            break

        view = frame.copy()
        h, w = view.shape[:2]

        # 取景参考框：拍摄时把商品放在框内，识别时用的是整图 + 主体检测
        m = int(min(w, h) * 0.12)
        cv2.rectangle(view, (m, m), (w - m, h - m), (0, 200, 0), 1)

        put_text(view, "PLU: %s" % (plu if plu else "____"), (20, 45), 1.1)
        put_text(view, "shots: %d" % saved, (w - 200, 45), 0.8, (0, 255, 0))
        if tip and time.time() < tip_until:
            put_text(view, tip, (20, h - 25), 0.7, (0, 255, 255))

        cv2.imshow("capture - {0} - SPACE shot / ESC exit".format(
            os.path.basename(os.path.dirname(os.path.abspath(__file__)))), view)
        key = cv2.waitKey(30) & 0xFF

        if key == 27:                      # ESC
            break
        elif key == 8:                     # 退格
            plu = plu[:-1]
        elif key in (ord('c'), ord('C')):
            plu = ""
        elif 0x30 <= key <= 0x39:          # 数字键
            plu += chr(key)
        elif key == 32:                    # 空格拍照
            if not plu:
                tip, tip_until = "input PLU first", time.time() + 2
            else:
                path = save_image(frame, plu)
                if path:
                    saved += 1
                    tip, tip_until = "saved -> %s" % os.path.relpath(path, BASE_DIR), time.time() + 2
                    print("已保存：%s" % path)
                else:
                    tip, tip_until = "save failed", time.time() + 2
        elif key in (ord('v'), ord('V')):   # 试识别
            if recognizer is None or not recognizer.enabled:
                tip, tip_until = "recognize not enabled", time.time() + 2
            else:
                result = recognizer.recognize(frame)
                if result:
                    tip, tip_until = "hit %s  score=%.3f" % (result[0], result[1]), time.time() + 3
                else:
                    tip, tip_until = "no match", time.time() + 3

    cap.release()
    cv2.destroyAllWindows()
    print("本次共拍摄 %d 张。下一步运行 rebuild_index.bat 重建特征库。" % saved)
    return 0


if __name__ == "__main__":
    sys.exit(main())
