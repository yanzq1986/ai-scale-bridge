# -*- coding: utf-8 -*-
"""根据 gallery 目录建立商品特征库。

目录约定（推荐）：
    gallery/
      1001001/*.jpg      <- 子目录名就是收银系统里的商品 PLU 编码
      1001002/*.jpg

也支持平铺：gallery/1001001.jpg，此时文件名（不含扩展名）作为 PLU。

用法：
    runtime\\python\\python.exe tools\\build_index.py
    runtime\\python\\python.exe tools\\build_index.py --gallery 目录 --index-dir 输出目录

生成：index/features.npy（N×512 归一化特征）、index/labels.json（每行对应的 PLU）
每次增删商品或补拍样张后，都要重新执行本脚本，再重启桥接服务。

说明：检索用 numpy 内积精确匹配，不依赖 faiss。
Windows 下 faiss 的 OpenMP 运行库会与 paddle 冲突（OMP Error #15），
而零售商品量级下精确检索本身就是毫秒级，无需近似索引。
"""
import argparse
import json
import os
import sys

import cv2
import numpy as np

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)
sys.path.insert(0, os.path.join(BASE_DIR, "PaddleClas"))

from ai_bridge import load_config  # noqa: E402

IMG_EXT = (".jpg", ".jpeg", ".png", ".bmp")


def imread(path):
    """cv2.imread 在 Windows 下不支持中文路径，改用 imdecode。"""
    data = np.fromfile(path, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def collect(gallery):
    """返回 [(图片路径, PLU标签)]，子目录名或文件名作为标签。"""
    items = []
    for name in sorted(os.listdir(gallery)):
        p = os.path.join(gallery, name)
        if os.path.isdir(p):
            for fn in sorted(os.listdir(p)):
                if fn.lower().endswith(IMG_EXT):
                    items.append((os.path.join(p, fn), name))
        elif name.lower().endswith(IMG_EXT):
            items.append((p, os.path.splitext(name)[0]))
    return items


def main():
    parser = argparse.ArgumentParser(description="建立商品特征库")
    parser.add_argument("--gallery", default=os.path.join(BASE_DIR, "gallery"))
    parser.add_argument("--index-dir", default=None, help="默认取配置文件里的 index_dir")
    args = parser.parse_args()

    if not os.path.isdir(args.gallery):
        print("样张目录不存在：%s" % args.gallery)
        return 1
    items = collect(args.gallery)
    if not items:
        print("没有图片。请按 PLU 建子目录放入样张，例如 gallery\\1001001\\a.jpg")
        return 1

    cfg = load_config()
    from paddleclas.deploy.python.predict_rec import RecPredictor
    rec = RecPredictor(cfg)

    feats, labels = [], []
    for i, (path, label) in enumerate(items):
        img = imread(path)
        if img is None:
            print("跳过无法读取的图片：%s" % path)
            continue
        # PaddleClas 要求 RGB 输入，OpenCV 读出的是 BGR
        feature = rec.predict([img[:, :, ::-1]])[0]
        feats.append(feature)
        labels.append(label)
        print("[%d/%d] %s <- %s" % (i + 1, len(items), label, os.path.basename(path)))

    if not feats:
        print("没有可用特征，建库失败")
        return 1

    x = np.asarray(feats, dtype="float32")
    index_dir = args.index_dir or cfg["IndexProcess"]["index_dir"]
    os.makedirs(index_dir, exist_ok=True)
    np.save(os.path.join(index_dir, "features.npy"), x)
    with open(os.path.join(index_dir, "labels.json"), "w", encoding="utf-8") as f:
        json.dump(labels, f, ensure_ascii=False, indent=1)

    print("建库完成：%d 张样张 / %d 个商品，特征维度 %d" % (len(feats), len(set(labels)), x.shape[1]))
    print("索引位置：%s" % index_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
