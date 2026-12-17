# -*- coding: utf-8 -*-
"""
AI 识别秤桥接服务 —— 替代"食方AI秤插件"

作用：
    在收银 PC 本地起一个 WebSocket 服务端（默认 ws://127.0.0.1:6589），
    用 PaddleClas(PP-ShiTuV2) 识别摄像头画面，用串口读电子秤重量，
    按食方插件协议把结果推给 ICE.POS 收银端。

    收银端 AiScaleService 已实现该协议，C# 代码无需改动。

协议（与收银端 FrmMain.AiScale_OnMessageReceived 保持一致）：
    收 cmd=100  data=[{name, plu, price, priceUnit, producType}]   商品档案下发（可能分多包）
    收 cmd=300  data={visible:true|false}                          识别开关
    发 cmd=200  {cmd:200, code:"00000", data:[{plu, name, price, weight}]}
                注意根级 code 必须为 "00000"，否则收银端会丢弃。

部署包已内置绿色 Python 3.8.10 与全部依赖（paddlepaddle 2.6.2 CPU 版、opencv、
websockets、pyserial），收银机无需安装 Python 环境，解压即用。

选用 3.8 而非更高版本的原因：Python 3.9+ 依赖 api-ms-win-core-path-l1-1-0.dll，
该文件只存在于 Windows 8 及以上，Windows 7 上无法启动。

Windows 7 用户注意：系统默认缺少 UCRT 运行库，首次使用前请先双击
install_vcredist.bat 安装微软 VC++ 运行库，否则 python.exe 会报
"计算机中丢失 api-ms-win-core..."。Windows 10/11 无需此步。

首次使用：
    1) 双击 capture.bat 拍样张：窗口内敲商品 PLU 数字，空格拍照。
       图片自动存到 gallery\<PLU>\，PLU 与收银系统的商品编码一致即可，
       识别结果直接就是 PLU，不需要再做名称映射。
    2) 双击 rebuild_index.bat 建索引。
    3) 双击 start.bat 启动服务。
   增删商品或补拍样张后，只需重新执行第 2 步，服务会自动热加载新索引，无需重启。

运行：
    start.bat                                  # 正常模式（串口秤 + 模型识别）
    runtime\python\python.exe ai_bridge.py --no-ai --mock-scale   # 无硬件联调
    runtime\python\python.exe ai_bridge.py --no-ai                # 有秤但暂无模型
    runtime\python\python.exe ai_bridge.py --port 6589            # 指定端口

!!! 重要 !!!
    Windows 串口是独占的。本服务要读 COM2，收银端就必须关掉自带的串口秤，
    把 ICE POS.exe.config 里 scaleEnabled 改成 0，否则两边都读不到重量。
"""

import argparse
import asyncio
import json
import os
import re
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

try:
    import websockets
except ImportError:
    websockets = None

# ============================ 配置区（按现场修改） ============================

# 监听所有网卡：收银端与本服务不在同一台机器时也能连；
# 同一台机器用 127.0.0.1 连接同样有效。
WS_HOST = os.environ.get("AI_BRIDGE_WS_HOST", "0.0.0.0")
WS_PORT = 6589

# ---- 电子秤（与收银端 app.config 的 scale* 配置保持一致）----
# 端口也可用环境变量覆盖，无需改代码：set AI_BRIDGE_SCALE_PORT=COM3
SCALE_PORT = os.environ.get("AI_BRIDGE_SCALE_PORT", "COM2")
SCALE_BAUD = int(os.environ.get("AI_BRIDGE_SCALE_BAUD", "9600"))
SCALE_BYTESIZE = 8
SCALE_PARITY = "N"            # N 无校验 / E 偶校验 / O 奇校验
SCALE_STOPBITS = 1
SCALE_UNIT = "KG"             # 秤输出的单位：KG 或 G（填 G 会自动除以 1000）
SCALE_REGEX = r"([-+]?\d+(?:\.\d+)?)"

# ---- 摄像头 ----
# 用 camera_test.bat 可查看本机哪些索引可用；也可用环境变量覆盖，无需改代码：
#   set AI_BRIDGE_CAMERA=1
CAMERA_INDEX = int(os.environ.get("AI_BRIDGE_CAMERA", "0"))
CAMERA_WIDTH = 1280
CAMERA_HEIGHT = 720

# ---- PaddleClas 推理 ----
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# PaddleClas 与配置默认取部署包内路径，解压到任意目录都能直接运行。
# 也可用环境变量覆盖，便于临时指向其它模型。
PADDLECLAS_DEPLOY_DIR = os.environ.get(
    "AI_BRIDGE_PADDLECLAS_DIR", os.path.join(BASE_DIR, "PaddleClas"))
PADDLECLAS_CONFIG = os.environ.get(
    "AI_BRIDGE_CONFIG", os.path.join(BASE_DIR, "configs", "inference_general.yaml"))


def load_config():
    """读取推理配置，并把相对路径转成部署包内的绝对路径（解压到任意目录都可用）。"""
    import yaml
    with open(PADDLECLAS_CONFIG, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    for key in ("det_inference_model_dir", "rec_inference_model_dir"):
        val = cfg["Global"].get(key)
        if val and not os.path.isabs(val):
            cfg["Global"][key] = os.path.normpath(os.path.join(BASE_DIR, val))

    idx_dir = cfg["IndexProcess"].get("index_dir")
    if idx_dir and not os.path.isabs(idx_dir):
        cfg["IndexProcess"]["index_dir"] = os.path.normpath(
            os.path.join(BASE_DIR, idx_dir))

    # PaddleClas 的 Predictor 既用属性访问又用 .get()，必须转成它自带的 AttrDict，
    # 直接用 yaml 返回的 dict 会报 AttributeError: 'dict' object has no attribute 'use_fp16'
    if PADDLECLAS_DEPLOY_DIR not in sys.path:
        sys.path.insert(0, PADDLECLAS_DEPLOY_DIR)
    from paddleclas.deploy.utils.config import AttrDict, create_attr_dict
    cfg = AttrDict(cfg)
    create_attr_dict(cfg)   # 注意：该函数原地转换，没有返回值
    return cfg

# ---- 识别与推送策略 ----
CONF_THRES = 0.55             # 相似度低于该值视为没认出来
MIN_WEIGHT = 0.005            # 小于该重量(kg)认为秤上没东西，不识别
WEIGHT_STABLE_DELTA = 0.003   # 重量波动小于该值算稳定
# 连续稳定次数与主循环间隔共同决定"放上商品到出结果"的等待时间。
# 2 次 × 0.15 秒 ≈ 0.3 秒，既能滤掉放秤瞬间的抖动，又不会明显拖慢响应。
WEIGHT_STABLE_COUNT = int(os.environ.get("AI_BRIDGE_STABLE", "2"))
PUSH_MIN_INTERVAL = 3.0       # 同一商品最短推送间隔(秒)，防重复入单
RECOGNIZE_INTERVAL = float(os.environ.get("AI_BRIDGE_INTERVAL", "0.15"))
# 是否启用主体检测。默认关闭：秤盘场景摄像头固定俯拍、商品总在画面中央，
# 而检测模型是 640x640 输入，在 CPU 上单次要 300ms 以上，纯属浪费。
# 若商品位置不固定、画面里有多个物体，可设 AI_BRIDGE_DET=1 打开。
USE_DET = os.environ.get("AI_BRIDGE_DET", "0") == "1"
# 关闭检测时，裁掉画面四周该比例的背景，只识别中央区域
CENTER_CROP_RATIO = float(os.environ.get("AI_BRIDGE_CROP", "0.15"))

# ==========================================================================


LOG_DIR = os.path.join(BASE_DIR, "logs")
LOG_FILE = os.path.join(LOG_DIR, "bridge.log")
LOG_MAX_BYTES = 5 * 1024 * 1024


def open_camera(index):
    """打开摄像头。

    Windows 上优先用 DSHOW 后端：OpenCV 默认走 MSMF，
    在部分 Windows 7 机器和较老的 USB 摄像头上会打不开或读不到帧。
    """
    import cv2
    # 探测不存在的索引时 OpenCV 会往 stderr 刷大量 WARN/ERROR，这里静音
    try:
        cv2.setLogLevel(0)
    except Exception:
        pass
    if os.name == "nt":
        cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        if cap is not None and cap.isOpened():
            return cap
        try:
            cap.release()
        except Exception:
            pass
    return cv2.VideoCapture(index)


def log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    # 同时写入文件：收银机上控制台窗口被关掉后，仍能事后排查问题
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > LOG_MAX_BYTES:
            os.replace(LOG_FILE, LOG_FILE + ".old")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def _to_serial_parity(value):
    """把 N/E/O 转成 pyserial 的常量"""
    import serial
    return {
        "N": serial.PARITY_NONE,
        "E": serial.PARITY_EVEN,
        "O": serial.PARITY_ODD,
    }.get(str(value).strip().upper(), serial.PARITY_NONE)


class ScaleReader:
    """后台线程持续读取串口秤，维护最新重量。断线自动重连。"""

    def __init__(self, mock=False, mock_weight=0.500):
        self._weight = 0.0
        self._lock = threading.Lock()
        self._ser = None
        self.error = ""
        self.mock = mock
        self.mock_weight = mock_weight
        self._connected_at = 0.0
        self._got_data = False
        self._warned_no_data = False
        self._buf = bytearray()

    def start(self):
        if self.mock:
            log("模拟秤已启用（不打开串口），固定重量 %.3fkg" % self.mock_weight)
            return
        t = threading.Thread(target=self._run, name="scale-reader", daemon=True)
        t.start()

    def _feed(self, raw):
        """把新到达的字节送入缓冲，按 \r / \n / ETX 切帧后逐行解析。"""
        self._buf.extend(raw)
        while True:
            index = -1
            for i, b in enumerate(self._buf):
                if b in (13, 10, 3):
                    index = i
                    break
            if index < 0:
                break
            line = bytes(self._buf[:index])
            del self._buf[:index + 1]
            self._parse_line(line)
        # 防止半截数据无限累积
        if len(self._buf) > 512:
            del self._buf[:-512]

    def _parse_line(self, raw):
        """解析一行原始数据，逻辑与收银端 ScaleService.ParseLine 保持一致。"""
        # 去掉 STX 等不可见控制字符
        text = "".join(chr(b) for b in raw if b >= 32 or b == 9).strip()
        if not text:
            return
        match = re.search(SCALE_REGEX, text)
        if not match:
            return
        try:
            weight = float(match.group(1))
        except ValueError:
            return
        if weight < 0:
            return
        unit = SCALE_UNIT.strip().upper()
        if unit == "G":
            weight /= 1000.0
        elif unit == "JIN":
            weight /= 2.0
        with self._lock:
            self._weight = weight

    def _run(self):
        try:
            import serial
        except ImportError:
            self.error = "缺少 pyserial"
            log("!! 缺少 pyserial，无法读秤，请执行：pip install pyserial")
            return
        while True:
            try:
                if self._ser is None:
                    self._ser = serial.Serial(
                        port=SCALE_PORT,
                        baudrate=SCALE_BAUD,
                        bytesize=SCALE_BYTESIZE,
                        parity=_to_serial_parity(SCALE_PARITY),
                        stopbits=SCALE_STOPBITS,
                        timeout=0.2,
                    )
                    self.error = ""
                    self._connected_at = time.time()
                    log("串口秤已连接：%s @ %d" % (SCALE_PORT, SCALE_BAUD))

                # 与收银端 ScaleService 一致：用 in_waiting 非阻塞取走已到达的字节，
                # 再按 \r / \n / ETX(0x03) 切帧。
                # readline() 只认 \n，遇到以 ETX 或纯 \r 结尾的秤会永远等不到换行，
                # 表现就是"串口已连接但重量一直为 0"。
                pending = self._ser.in_waiting
                if pending:
                    raw = self._ser.read(pending)
                else:
                    raw = self._ser.read(1)     # 阻塞等 1 字节，受 timeout 限制
                if not raw:
                    # 串口开着却一直没数据，多半是波特率不对或秤没开连续发送
                    if (not self._got_data and not self._warned_no_data
                            and time.time() - self._connected_at > 10):
                        self._warned_no_data = True
                        log("!! 串口已打开，但 10 秒内没有收到任何数据")
                        log("!! 请运行 scale_test.bat 扫描波特率，并确认秤为连续发送模式")
                    continue
                self._got_data = True
                self._feed(raw)
            except Exception as ex:
                # 串口被占用或拔线，3 秒后重试
                if self._ser is not None:
                    try:
                        self._ser.close()
                    except Exception:
                        pass
                    self._ser = None
                err = str(ex)
                # 错误内容变化时才记录，避免每 3 秒刷一条同样的日志
                if err != self.error:
                    self.error = err
                    log("!! 串口秤读取失败：%s（每 3 秒自动重试）" % err)
                    log("!! 请确认 %s 存在、未被收银软件占用，且 scaleEnabled=0" % SCALE_PORT)
                time.sleep(3)

    def get_weight(self):
        if self.mock:
            return self.mock_weight
        with self._lock:
            return self._weight


class AiRecognizer:
    """封装 PaddleClas 的 SystemPredictor，输出 (PLU, 相似度)。"""

    def __init__(self, enabled=True, index_dir=None, debug=False):
        self.rec = None
        self.det = None
        self.features = None
        self.labels = []
        self.enabled = False
        self.load_error = ""
        self.index_dir = index_dir
        self._index_mtime = 0.0
        self.debug = debug
        if enabled:
            self._load()

    def _load_feature(self):
        """只加载特征库（不重载模型），用于建库后热更新。"""
        import numpy as np
        fpath = os.path.join(self.index_dir, "features.npy")
        with open(os.path.join(self.index_dir, "labels.json"), encoding="utf-8") as f:
            labels = json.load(f)
        self.features = np.load(fpath)
        self.labels = labels
        try:
            self._index_mtime = os.path.getmtime(fpath)
        except OSError:
            self._index_mtime = 0.0

    def maybe_reload(self):
        """样张增补并重建索引后，无需重启服务即刻生效。"""
        if not self.enabled:
            return
        try:
            mtime = os.path.getmtime(os.path.join(self.index_dir, "features.npy"))
        except OSError:
            return
        if mtime == self._index_mtime:
            return
        try:
            self._load_feature()
            log("特征库已更新，自动重载：%d 个商品" % len(set(self.labels)))
        except Exception as ex:
            log("特征库重载失败，继续使用旧索引：%s" % ex)

    def _load(self):
        try:
            cfg = load_config()
            if self.index_dir:
                cfg["IndexProcess"]["index_dir"] = self.index_dir
            self.index_dir = cfg["IndexProcess"]["index_dir"]

            sys.path.insert(0, PADDLECLAS_DEPLOY_DIR)
            from paddleclas.deploy.python.predict_rec import RecPredictor
            from paddleclas.deploy.python.predict_det import DetPredictor

            self._load_feature()

            self.rec = RecPredictor(cfg)
            self.det = DetPredictor(cfg)
            self.enabled = True

            # 预热：先跑一次空推理，把算子初始化开销提前到启动阶段，
            # 避免第一件商品识别时额外卡顿数秒。
            try:
                import numpy as np
                dummy = np.zeros((224, 224, 3), dtype="uint8")
                self.rec.predict([dummy])
            except Exception:
                pass

            log("模型加载完成：%d 张样张 / %d 个商品" % (len(self.labels), len(set(self.labels))))
        except Exception as ex:
            self.load_error = str(ex)
            self.enabled = False
            log("!! 模型加载失败：%s" % ex)
            log("!! 样张拍好后先运行 rebuild_index.bat 建库；也可先用 --no-ai 验证协议")

    def recognize(self, frame):
        """返回 (plu, score)，没认出来返回 None"""
        if not self.enabled:
            if self.debug:
                log("识别未启用：模型未加载（%s）" % (self.load_error or "未知原因"))
            return None
        try:
            import numpy as np
            # OpenCV 读出的是 BGR，PaddleClas 推理要求 RGB
            img = frame[:, :, ::-1]
            best_label, best_score = None, 0.0
            for box in self._candidate_boxes(img):
                x1, y1, x2, y2 = [int(v) for v in box]
                crop = img[y1:y2, x1:x2]
                if crop.size == 0:
                    continue
                feature = self.rec.predict([crop])[0]     # 输出已做 L2 归一化
                scores = self.features @ feature          # 内积即余弦相似度
                i = int(np.argmax(scores))
                if float(scores[i]) > best_score:
                    best_score = float(scores[i])
                    best_label = self.labels[i]
        except Exception as ex:
            log("识别异常：%s" % ex)
            return None

        # debug 时把最佳匹配和分数打出来，便于判断是"没匹配"还是"分数不够"
        if self.debug:
            log("最佳匹配：%s 分数=%.3f（阈值 %.2f）" % (best_label, best_score, CONF_THRES))

        if not best_label or best_score < CONF_THRES:
            return None
        plu = self._normalize_plu(best_label)
        if not plu:
            return None
        return plu, best_score

    def _candidate_boxes(self, img):
        """返回待识别区域。

        默认不做主体检测，直接取画面中央区域。
        秤盘场景摄像头固定俯拍、商品总在中央，跳过 640x640 的检测推理
        能省掉 300ms 以上，是单次识别提速的关键。
        需要时用环境变量 AI_BRIDGE_DET=1 打开检测。
        """
        import numpy as np
        h, w = img.shape[:2]
        mx = int(w * CENTER_CROP_RATIO)
        my = int(h * CENTER_CROP_RATIO)

        if not USE_DET or self.det is None:
            return [np.array([mx, my, w - mx, h - my])]

        boxes = []
        try:
            for d in self.det.predict(img) or []:
                boxes.append(d["bbox"])
        except Exception as ex:
            log("主体检测异常，改用中央区域识别：%s" % ex)

        best_box, best_area = None, 0.0
        for box in boxes:
            x1, y1, x2, y2 = [float(v) for v in box]
            area = max(0.0, x2 - x1) * max(0.0, y2 - y1)
            if area > best_area:
                best_area = area
                best_box = box
        if best_box is not None:
            return [best_box]

        return [np.array([mx, my, w - mx, h - my])]

    @staticmethod
    def _normalize_plu(label):
        """标签可能是 '1001001'、'1001001_苹果' 或图片路径，统一取 PLU 数字部分"""
        text = str(label).strip()
        if text.isdigit():
            return text
        # 取最长的一段数字，避免误取路径中的序号（如 01.jpg）
        nums = re.findall(r"\d+", text)
        if nums:
            return max(nums, key=len)
        return text


class Bridge:
    """WebSocket 服务端 + 识别调度"""

    def __init__(self, recognizer, scale, ai_enabled=True, camera_index=CAMERA_INDEX, debug=False):
        self.recognizer = recognizer
        self.scale = scale
        self.ai_enabled = ai_enabled
        self.camera_index = camera_index
        self.debug = debug
        self._had_weight = False        # 上一轮秤上有没有东西，用于状态变化上报
        self._nomatch_at = 0.0          # 识别失败日志限频用
        self._started_at = time.time()
        self._warned_no_weight = False

        self.clients = set()
        self.products = {}          # plu -> 商品档案
        self.visible = True         # cmd=300 控制
        self._cap = None
        self._cap_fail = 0

        self._stable_weight = 0.0
        self._stable_count = 0
        self._last_push = {}        # plu -> (weight, timestamp)
        self._awaiting_clear = False  # 已入单，等待秤盘清空

    # ---------------- WebSocket ----------------
    async def handle(self, websocket, path=None):
        self.clients.add(websocket)
        log("收银端已连接，当前连接数 %d" % len(self.clients))
        try:
            async for raw in websocket:
                try:
                    msg = json.loads(raw)
                except Exception:
                    log("收到非法报文，已忽略")
                    continue
                await self._on_message(msg)
        except Exception as ex:
            log("连接异常：%s" % ex)
        finally:
            self.clients.discard(websocket)
            log("收银端断开，当前连接数 %d" % len(self.clients))

    async def _on_message(self, msg):
        cmd = msg.get("cmd")
        if cmd == 100:
            data = msg.get("data") or []
            for item in data:
                plu = str(item.get("plu", "")).strip()
                if plu:
                    self.products[plu] = item
            log("收到商品档案 %d 条，累计 %d 条" % (len(data), len(self.products)))
        elif cmd == 300:
            data = msg.get("data") or {}
            self.visible = bool(data.get("visible", True))
            log("识别开关：%s" % ("开" if self.visible else "关"))
        else:
            log("忽略未知指令 cmd=%s" % cmd)

    async def broadcast(self, payload):
        if not self.clients:
            return 0
        text = json.dumps(payload, ensure_ascii=False)
        dead = []
        sent = 0
        for ws in list(self.clients):
            try:
                await ws.send(text)
                sent += 1
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)
        return sent

    # ---------------- 识别调度 ----------------
    async def detection_loop(self, executor):
        loop = asyncio.get_running_loop()
        while True:
            try:
                payload = await loop.run_in_executor(executor, self._step)
                if payload:
                    if not self.clients:
                        # 识别出来了却没人接，收银端那边看不到任何变化
                        log("!! 识别成功，但没有收银端连接，无法推送")
                        log("!! 请检查收银端 aiScaleEnabled=1、aiScaleUrl=ws://127.0.0.1:%d" % WS_PORT)
                    else:
                        sent = await self.broadcast(payload)
                        item = payload["data"][0]
                        log("已推送识别结果：PLU=%s 重量=%.3fkg -> %d 个收银端"
                            % (item.get("plu"), item.get("weight", 0), sent))
            except Exception:
                log("主循环异常：\n%s" % traceback.format_exc())
            await asyncio.sleep(RECOGNIZE_INTERVAL)

    def _report_weight(self, weight):
        """重量状态变化时上报一次，便于确认秤到底有没有读数。"""
        has = weight >= MIN_WEIGHT
        if self.debug:
            log("重量 %.3fkg" % weight)
            return
        if has != self._had_weight:
            self._had_weight = has
            if has:
                log("秤上检测到重量 %.3fkg，开始识别" % weight)
            else:
                log("秤盘已清空，等待下一件商品")
        # 长时间读不到重量时主动告警一次，避免"放上商品却毫无反应"
        if (not has and not self._warned_no_weight
                and time.time() - self._started_at > 30):
            self._warned_no_weight = True
            log("!! 已运行 30 秒，秤读数始终为 0")
            log("!! 若商品已放在秤上，请运行 scale_test.bat 检查串口和波特率")

    def _step(self):
        """同步步骤：重量稳定 -> 抓帧 -> 识别 -> 组装报文。全部在单线程执行器里跑。"""
        if not self.visible:
            self._reset_stable()
            return None

        weight = self.scale.get_weight()
        self._report_weight(weight)

        # 商品已入单但还没从秤上拿走：一直等待，直到重量归零才允许下一次推送。
        # 否则商品静置在秤上会每隔 PUSH_MIN_INTERVAL 秒重复入单。
        if self._awaiting_clear:
            if weight < MIN_WEIGHT:
                self._awaiting_clear = False
                self._last_push.clear()
                self._reset_stable()
            return None

        if weight < MIN_WEIGHT:
            self._reset_stable()
            return None

        # 重量防抖：连续 N 次波动不大才算稳定
        if abs(weight - self._stable_weight) <= WEIGHT_STABLE_DELTA:
            self._stable_count += 1
        else:
            self._stable_weight = weight
            self._stable_count = 1
        if self._stable_count < WEIGHT_STABLE_COUNT:
            return None

        if not self.ai_enabled:
            return self._fake_payload(weight)

        frame = self._grab()
        if frame is None:
            if self.debug:
                log("抓帧失败，跳过本轮")
            return None

        self.recognizer.maybe_reload()
        result = self.recognizer.recognize(frame)
        if result is None:
            # 限频：识别失败时最多每 5 秒提示一次，避免刷屏
            now = time.time()
            if now - self._nomatch_at > 5:
                self._nomatch_at = now
                log("未认出商品（样张库里没有该商品，或相似度低于 %.2f）。"
                    "可用 probe.bat 查看实际分数" % CONF_THRES)
            return None
        plu, score = result

        # 收银端已下发档案时，只推档案里存在的 PLU
        if self.products and plu not in self.products:
            log("识别到 %s，但商品档案里没有，已跳过" % plu)
            return None

        # 同一商品短时间内不重复推送
        last = self._last_push.get(plu)
        now = time.time()
        if last and (now - last[1]) < PUSH_MIN_INTERVAL and abs(last[0] - weight) < WEIGHT_STABLE_DELTA:
            return None
        self._last_push[plu] = (weight, now)
        self._awaiting_clear = True

        info = self.products.get(plu, {})
        log("识别成功：%s %s 相似度=%.2f 重量=%.3fkg" % (plu, info.get("name", ""), score, weight))
        return {
            "cmd": 200,
            "code": "00000",
            "data": [
                {
                    "plu": plu,
                    "name": info.get("name", ""),
                    "price": info.get("price", 0),
                    "weight": round(weight, 3),
                }
            ],
        }

    def _fake_payload(self, weight):
        """--no-ai 联调模式：用收到的第一个商品回一条假结果，仅用于验证链路"""
        if not self.products:
            return None
        plu, info = next(iter(self.products.items()))
        last = self._last_push.get(plu)
        now = time.time()
        if last and (now - last[1]) < PUSH_MIN_INTERVAL:
            return None
        self._last_push[plu] = (weight, now)
        self._awaiting_clear = True
        log("[联调模式] 回推 %s 重量=%.3fkg" % (plu, weight))
        return {
            "cmd": 200,
            "code": "00000",
            "data": [
                {
                    "plu": plu,
                    "name": info.get("name", ""),
                    "price": info.get("price", 0),
                    "weight": round(weight, 3),
                }
            ],
        }

    def _grab(self):
        try:
            import cv2
        except ImportError:
            return None

        if self._cap is None:
            self._cap = open_camera(self.camera_index)
            if not self._cap.isOpened():
                log("!! 摄像头打开失败：索引 %d。先运行 camera_test.bat 查看可用索引" % self.camera_index)
                self._cap = None
                return None
            self._cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAMERA_WIDTH)
            self._cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAMERA_HEIGHT)
            # 缓冲只保留 1 帧，否则 read 可能拿到几百毫秒前的旧画面
            try:
                self._cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:
                pass
            log("摄像头已就绪（索引 %d）" % self.camera_index)
        # 先 grab 一次丢弃积压帧，再 read 取当前画面，降低抓帧延迟
        self._cap.grab()
        ok, frame = self._cap.read()
        if not ok:
            # USB 摄像头掉线后 read 会持续失败，主动释放，下一轮循环重建
            self._cap_fail += 1
            if self._cap_fail >= 5:
                log("摄像头连续读取失败，正在重新连接")
                try:
                    self._cap.release()
                except Exception:
                    pass
                self._cap = None
                self._cap_fail = 0
            return None
        self._cap_fail = 0
        return frame

    def _reset_stable(self):
        self._stable_weight = 0.0
        self._stable_count = 0


async def run(args):
    scale = ScaleReader(mock=args.mock_scale)
    scale.start()

    recognizer = AiRecognizer(enabled=not args.no_ai, debug=args.debug)
    bridge = Bridge(recognizer, scale, ai_enabled=not args.no_ai,
                    camera_index=args.camera, debug=args.debug)

    log("=" * 60)
    log("AI 秤桥接服务启动：ws://%s:%d" % (WS_HOST, args.port))
    try:
        import socket as _socket
        local_ips = _socket.gethostbyname_ex(_socket.gethostname())[2]
        log("本机 IP：%s" % (", ".join(local_ips) if local_ips else "未获取"))
    except Exception:
        pass
    log("未连接收银端时，放商品会提示「没有收银端连接」")
    log("秤端口=%s 单位=%s  识别=%s  秤=%s" % (
        SCALE_PORT, SCALE_UNIT,
        "关(联调)" if args.no_ai else "开",
        "模拟" if args.mock_scale else "串口"))
    log("摄像头索引=%d  诊断模式=%s" % (args.camera, "开" if args.debug else "关"))
    # 打印系统实际串口，配置端口不存在时能立刻发现
    if not args.mock_scale:
        try:
            from serial.tools import list_ports
            names = [p.device for p in list_ports.comports()]
            log("系统串口：%s" % (", ".join(names) if names else "无"))
            if names and SCALE_PORT not in names:
                log("!! 配置的 %s 不在串口列表里，请运行 scale_test.bat 确认正确端口" % SCALE_PORT)
        except Exception:
            pass
    log("收银端需配置：aiScaleEnabled=1  aiScaleUrl=ws://%s:%d" % (WS_HOST, args.port))
    log("提醒：收银端 scaleEnabled 必须改为 0，否则串口冲突")
    log("=" * 60)

    executor = ThreadPoolExecutor(max_workers=1)
    async with websockets.serve(bridge.handle, WS_HOST, args.port, max_size=8 * 1024 * 1024):
        await bridge.detection_loop(executor)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    parser = argparse.ArgumentParser(description="AI 识别秤桥接服务（替代食方插件）")
    parser.add_argument("--port", type=int, default=WS_PORT, help="WebSocket 端口，默认 6589")
    parser.add_argument("--no-ai", action="store_true", help="联调模式：不加载模型，回假结果验证链路")
    parser.add_argument("--mock-scale", action="store_true", help="模拟秤：不打开串口，固定重量 0.5kg（无秤联调用）")
    parser.add_argument("--camera", type=int, default=CAMERA_INDEX, help="摄像头索引，默认取 AI_BRIDGE_CAMERA 或 0")
    parser.add_argument("--debug", action="store_true", help="诊断模式：每轮打印重量、匹配分数等细节")
    args = parser.parse_args()

    if websockets is None:
        sys.exit("缺少依赖，请先执行：pip install websockets pyserial opencv-python numpy pyyaml")

    asyncio.run(run(args))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("已退出")
