# -*- coding: utf-8 -*-
"""单次识别诊断：读一帧画面，打印每个候选区域的前 3 个匹配和分数。

不依赖收银端和电子秤，也不受阈值拦截——分数会如实打印，
用来判断到底是「样张库里没有这个商品」还是「分数不够（默认阈值 0.55）」。

用法：probe.bat
      probe.bat --camera 1 --save
"""
import argparse
import os
import sys

import cv2
import numpy as np

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)
sys.path.insert(0, os.path.join(BASE_DIR, "PaddleClas"))

import ai_bridge  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="单次识别诊断")
    parser.add_argument("--camera", type=int, default=ai_bridge.CAMERA_INDEX)
    parser.add_argument("--save", action="store_true", help="把当前画面存到 logs\\probe.jpg")
    args = parser.parse_args()

    rec = ai_bridge.AiRecognizer()
    if not rec.enabled:
        print("模型未就绪：%s" % rec.load_error)
        print("请先运行 rebuild_index.bat 建立特征库（gallery 目录需要有商品样张）")
        return 1

    print("商品库：%d 张样张 / %d 个商品，阈值 %.2f"
          % (len(rec.labels), len(set(rec.labels)), ai_bridge.CONF_THRES))

    cap = ai_bridge.open_camera(args.camera)
    if not cap.isOpened():
        print("摄像头打开失败：索引 %d，先运行 camera_test.bat 检查" % args.camera)
        return 1

    # 刚打开时前几帧常是黑的，多读几帧
    frame = None
    for _ in range(8):
        ok, f = cap.read()
        if ok and f is not None:
            frame = f
    cap.release()
    if frame is None:
        print("读取摄像头画面失败，摄像头可能被其它程序占用")
        return 1

    if args.save:
        log_dir = os.path.join(BASE_DIR, "logs")
        os.makedirs(log_dir, exist_ok=True)
        path = os.path.join(log_dir, "probe.jpg")
        ok, buf = cv2.imencode(".jpg", frame)
        if ok:
            buf.tofile(path)
            print("当前画面已保存：%s" % path)

    img = frame[:, :, ::-1]
    boxes = rec._candidate_boxes(img)
    print("\n共 %d 个候选区域（主体检测框 + 整图兜底）：" % len(boxes))

    best_overall = 0.0
    for n, box in enumerate(boxes, 1):
        x1, y1, x2, y2 = [int(v) for v in box]
        crop = img[y1:y2, x1:x2]
        if crop.size == 0:
            continue
        feature = rec.rec.predict([crop])[0]
        scores = rec.features @ feature
        # 同一商品可能有多张样张，按 PLU 去重，只保留每个商品的最高分
        picks, seen = [], set()
        for i in np.argsort(-scores):
            label = rec.labels[i]
            if label in seen:
                continue
            seen.add(label)
            picks.append("%s=%.3f" % (label, scores[i]))
            if len(picks) >= 3:
                break
        print("  区域 %d (%dx%d): %s" % (n, x2 - x1, y2 - y1, "  ".join(picks)))
        best_overall = max(best_overall, float(scores[int(np.argmax(scores))]))

    print()
    if best_overall >= ai_bridge.CONF_THRES:
        print("最高分 %.3f >= 阈值 %.2f，正常应当能识别并入单"
              % (best_overall, ai_bridge.CONF_THRES))
    else:
        print("最高分 %.3f < 阈值 %.2f，所以不会入单" % (best_overall, ai_bridge.CONF_THRES))
        print("两种可能：")
        print("  1) 库里没有这个商品 -> 用 capture.bat 补拍样张后重建索引")
        print("  2) 有该商品但拍得不像 -> 补拍不同角度、真实灯光下的样张")
        print("确实需要放宽时，可调低 ai_bridge.py 里的 CONF_THRES")
    return 0


if __name__ == "__main__":
    sys.exit(main())
