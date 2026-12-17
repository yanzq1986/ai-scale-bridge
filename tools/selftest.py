# -*- coding: utf-8 -*-
"""部署包自检：验证模型加载、特征提取、检索、桥接解析整条链路。

不需要摄像头和电子秤，用程序生成的测试图建库再查询。
查询同一张图，理论上应当命中它自己（相似度接近 1）。

用法：python tools\\selftest.py
"""
import os
import subprocess
import sys

import cv2
import numpy as np

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)
sys.path.insert(0, os.path.join(BASE_DIR, "PaddleClas"))

import ai_bridge  # noqa: E402
from ai_bridge import load_config  # noqa: E402

GALLERY = os.path.join(BASE_DIR, "tools", "selftest_gallery")
INDEX = os.path.join(BASE_DIR, "tools", "selftest_index")


def make_images():
    """造 3 个测试"商品"，每个 2 张样张。只验证链路，不代表真实识别效果。"""
    specs = {"1001001": (40, 40, 220), "1001002": (60, 200, 60), "1001003": (220, 60, 60)}
    for plu, color in specs.items():
        d = os.path.join(GALLERY, plu)
        os.makedirs(d, exist_ok=True)
        for k in range(2):
            img = np.full((320, 320, 3), color, np.uint8)
            cv2.circle(img, (160, 160), 90 + k * 12, (255, 255, 255), 6)
            cv2.putText(img, plu, (50, 300), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)
            cv2.imwrite(os.path.join(d, "%d.jpg" % k), img)
    print("测试样张已生成：%s" % GALLERY)


def build():
    # 绿色包用包内 Python，源码运行用当前解释器
    py = os.path.join(BASE_DIR, "runtime", "python", "python.exe")
    if not os.path.exists(py):
        py = sys.executable
    script = os.path.join(BASE_DIR, "tools", "build_index.py")
    r = subprocess.run([py, script, "--gallery", GALLERY, "--index-dir", INDEX])
    if r.returncode != 0:
        raise SystemExit("建库失败")


def query():
    # 走桥接脚本真实的加载路径，索引目录指向自检库
    recognizer = ai_bridge.AiRecognizer(index_dir=INDEX)
    if not recognizer.enabled:
        print("模型加载失败：%s" % recognizer.load_error)
        return 1

    print("\n--- 逐张查询（应命中同 PLU）---")
    ok = True
    for plu in sorted(os.listdir(GALLERY)):
        path = os.path.join(GALLERY, plu, "0.jpg")
        frame = cv2.imread(path)
        result = recognizer.recognize(frame)
        print("样张 %s -> %s" % (plu, result))
        if not result or result[0] != plu:
            ok = False

    print("\n自检结果：%s" % ("通过" if ok else "未通过（分数阈值或库匹配有问题）"))
    return 0 if ok else 1


if __name__ == "__main__":
    make_images()
    build()
    sys.exit(query())
