# AI Scale Bridge — AI 识别电子秤桥接服务

一个独立的本地服务，把「摄像头商品识别」与「电子秤重量」结合起来，通过 WebSocket 把识别结果推送给收银软件（ICEPOS），实现放秤即入单。

不依赖任何商业 AI 插件，使用 PaddleClas PP-ShiTuV2 做商品识别。本仓库只包含源码，Python 依赖用包管理工具安装，模型、推理代码、绿色版运行时等大文件不入库（见下文「依赖与模型获取」）。

## 工作原理

```
商品放上秤
   │
   ├─ 串口读重量（CR/LF/ETX 切帧）
   │        ↓ 重量稳定（连续 2 次波动 < 3g）
   ├─ 摄像头抓帧（取中央区域，跳过主体检测）
   │        ↓ PP-ShiTu 特征提取 + 特征库内积检索
   └─ 识别到商品 PLU
            ↓
      WebSocket 推送 cmd=200
            ↓
      收银端自动入单（商品 + 重量）
```

特征库完全本地，可离线运行。首次使用需要拍摄商品样张建立特征库。

## 依赖与模型获取

本仓库**不包含**以下内容，避免仓库体积过大：

| 内容 | 说明 | 获取方式 |
|---|---|---|
| Python 依赖 | paddlepaddle / opencv / numpy / websockets / pyserial / PyYAML | `pip install -r requirements.txt` |
| PaddleClas 推理代码 | PP-ShiTuV2 的 deploy 推理脚本 | `tools\download_assets.ps1` + `tools\fetch_paddleclas.ps1` |
| PP-ShiTuV2 预训练模型 | 主体检测 + 特征提取（约 48MB） | `tools\download_assets.ps1` |
| 绿色版 Python 运行时 | 仅绿色部署包需要，源码运行不需要 | `tools\setup_runtime.ps1` |

获取推理代码与模型（在仓库根目录执行，PowerShell）：

```bat
powershell -ExecutionPolicy Bypass -File tools\download_assets.ps1
powershell -ExecutionPolicy Bypass -File tools\fetch_paddleclas.ps1
```

脚本会写入两个目录，并解压出以下模型：

```
PaddleClas\paddleclas\deploy\    PP-ShiTuV2 推理脚本
models\picodet_PPLCNet_x2_5_mainbody_lite_v1.0_infer\    主体检测模型
models\general_PPLCNetV2_base_pretrained_v1.0_infer\     特征提取模型
```

也可以手动下载（与脚本同源）：

- 推理脚本：`https://gitee.com/paddlepaddle/PaddleClas/raw/release/2.5/deploy/...`
- 检测模型：`https://paddle-imagenet-models-name.bj.bcebos.com/dygraph/rec/models/inference/picodet_PPLCNet_x2_5_mainbody_lite_v1.0_infer.tar`
- 识别模型：`https://paddle-imagenet-models-name.bj.bcebos.com/dygraph/rec/models/inference/PP-ShiTuV2/general_PPLCNetV2_base_pretrained_v1.0_infer.tar`

## 快速开始（源码运行）

1. 安装 Python 3.8（推荐 3.8.10，最后一个支持 Windows 7 的版本；3.8 ~ 3.11 均可）
2. 安装依赖：

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

3. 获取推理代码与模型（见上一节两条 PowerShell 命令）
4. 运行 `selftest.bat` 或 `python tools\selftest.py`，看到「自检结果：通过」说明模型可正常加载
5. 运行 `capture.bat` 拍摄商品样张（敲 PLU 数字 → 空格拍照 → ESC 退出）
6. 运行 `rebuild_index.bat` 建立特征库
7. 运行 `start.bat`（或 `python ai_bridge.py`）启动服务
8. 启动收银端，进入商品录入界面

> `.bat` 脚本会优先使用 `runtime\python\python.exe`（绿色部署包），不存在时自动改用 PATH 中的 `python`，所以源码模式与绿色包模式共用同一批入口。

## 启动脚本一览

| 脚本 | 用途 |
|---|---|
| `start.bat` | 启动正式服务 |
| `start_mock.bat` | 联调模式：不需要秤和模型，推送假数据，验证收银端链路 |
| `capture.bat` | 拍摄商品样张 |
| `rebuild_index.bat` | 根据样张重建特征库（服务运行时会自动热加载） |
| `selftest.bat` | 离线自检，验证模型与依赖完整性 |
| `camera_test.bat` | 枚举可用摄像头，逐个试开并截图 |
| `scale_test.bat` | 扫描串口与波特率，打印原始数据与解析出的重量 |
| `probe.bat` | 识别诊断，打印所有候选区域的实际得分，不受阈值拦截 |
| `install_vcredist.bat` | 安装 VC++ 2015-2022 运行库（仅绿色包 + Win7 需要） |

## 配置

所有配置都在 [ai_bridge.py](ai_bridge.py) 顶部的配置区，或可通过环境变量覆盖（环境变量优先，无需改代码）。

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `AI_BRIDGE_SCALE_PORT` | `COM2` | 电子秤串口 |
| `AI_BRIDGE_SCALE_BAUD` | `9600` | 串口波特率 |
| `AI_BRIDGE_CAMERA` | `0` | 摄像头索引 |
| `AI_BRIDGE_WS_HOST` | `0.0.0.0` | WebSocket 监听地址 |
| `AI_BRIDGE_STABLE` | `2` | 重量连续稳定次数 |
| `AI_BRIDGE_INTERVAL` | `0.15` | 主循环间隔（秒） |
| `AI_BRIDGE_DET` | `0` | 是否启用主体检测（`1` 开启，会慢 300ms+） |
| `AI_BRIDGE_CROP` | `0.15` | 关闭检测时，裁掉画面四周的比例 |
| `AI_BRIDGE_PADDLECLAS_DIR` | `PaddleClas` | PaddleClas 推理代码目录 |
| `AI_BRIDGE_CONFIG` | `configs\inference_general.yaml` | 推理配置 |

示例：临时用 COM3、波特率 4800 启动

```bat
set AI_BRIDGE_SCALE_PORT=COM3
set AI_BRIDGE_SCALE_BAUD=4800
start.bat
```

## 收银端配置

编辑 `ICE POS.exe.config`：

```xml
<add key="aiScaleEnabled" value="1"/>
<add key="aiScaleUrl" value="ws://127.0.0.1:6589"/>
<add key="scaleEnabled" value="0"/>   <!-- 必须关闭，否则与桥接服务争抢串口 -->
```

注意 `ICE POS.exe` 与 `ICE POS.exe.config` 文件名必须严格对应，否则配置读不到。

## 建立商品样张库

样张放在 `gallery\<PLU>\` 目录下，**目录名必须与收银系统的商品编码（PLU）完全一致**。

```
gallery\
  1001001\          ← 苹果
    01_153045.jpg
    02_153102.jpg
  1001002\          ← 香蕉
    01_154210.jpg
```

建议每个商品拍 3–5 张，覆盖不同角度、不同摆放方向、不同光照。拍完运行 `rebuild_index.bat`。

服务运行时会监测特征库文件变化并自动热加载，**无需重启服务**。

## 性能

| 项目 | 数值 |
|---|---|
| 单次识别（本机实测） | 54ms |
| 端到端响应（理论） | 约 0.35s |
| 端到端响应（普通收银机） | 约 0.5–0.8s |

提速的关键是**跳过 640×640 主体检测**——秤盘场景摄像头固定俯拍，商品总在画面中央，直接裁切中央区域识别即可。如果商品位置不固定，可设 `AI_BRIDGE_DET=1` 重新启用检测。

## 故障排查

### 放上商品没反应

按顺序检查 `logs\bridge.log`：

| 日志内容 | 原因 | 处理 |
|---|---|---|
| `模型加载失败` | 特征库为空 | 先拍样张，再 `rebuild_index.bat` |
| `串口秤读取失败` | 串口被占用或不存在 | 关闭收银端 `scaleEnabled`；跑 `scale_test.bat` |
| `串口已打开，但 10 秒内没有收到任何数据` | 波特率不对 | 跑 `scale_test.bat` 扫描 |
| `秤上检测到重量` 但 `未认出商品` | 相似度不够 | 跑 `probe.bat` 看实际得分 |
| `识别成功，但没有收银端连接` | 收银端未连上 | 检查收银端 `aiScaleEnabled` 是否为 `1` |
| `已推送识别结果 -> 1 个收银端` 但收银端无反应 | 收银端不在商品录入状态 | 切到商品录入界面 |

### 模型/推理代码缺失

`selftest` 或启动日志提示找不到 `PaddleClas`、`models` 时，重新执行「依赖与模型获取」中的两条 PowerShell 脚本。

### 提示「丢失 api-ms-win-core」

只出现在绿色部署包 + Windows 7 场景：运行 `install_vcredist.bat`。源码运行请直接使用 Python 3.8 及以上版本。

### 提示「此平台不支持 WebSocket 协议」

这是 .NET Framework 的 `ClientWebSocket` 依赖 Windows 8+ 的 HTTP.sys 所致。收银端已改用纯托管的 RFC6455 实现（`TcpClient`），Win7 可用，请使用最新编译的 `ICE POS.exe`。

## 通信协议

基于 WebSocket 文本帧，JSON 格式。

**收银端 → 桥接服务（cmd=100，下发商品档案）**

```json
{
  "cmd": 100,
  "data": [
    {"name": "苹果", "plu": "1001001", "price": 5.5, "priceUnit": "KG", "producType": "KGM"}
  ]
}
```

**桥接服务 → 收银端（cmd=200，识别结果）**

```json
{
  "cmd": 200,
  "code": "00000",
  "data": [
    {"plu": "1001001", "name": "苹果", "price": 5.5, "weight": 1.234, "weightUnit": "KG"}
  ]
}
```

## 打包绿色部署包（可选）

面向没有 Python 环境的收银机时，可打成「解压即用」的绿色包：

```bat
powershell -ExecutionPolicy Bypass -File tools\setup_runtime.ps1   # 下载 Python 3.8.10 + 依赖到 runtime\
powershell -ExecutionPolicy Bypass -File tools\pack.ps1            # 打包到 dist\AI-Scale-Bridge.zip
```

打包脚本依赖 `tools\wheels38\`、`tools\wheels\` 下的离线 wheel 缓存（体积大，未入库）；没有缓存时 `setup_runtime.ps1` 会从镜像在线下载。

## 目录结构

```
ai-scale-bridge\
  ai_bridge.py          主程序
  requirements.txt      Python 依赖（pip 安装）
  configs\              推理配置
  PaddleClas\           PP-ShiTuV2 推理脚本（脚本下载，不入库）
  models\               预训练模型（脚本下载，不入库）
  gallery\              商品样张（按 PLU 分目录，本地数据）
  index\                特征库（features.npy / labels.json，本地生成）
  logs\                 运行日志（bridge.log，5MB 自动轮转）
  tools\                采集、建库、诊断、下载、打包脚本
  runtime\              绿色版 Python（脚本生成，不入库）
  dist\                 部署包产物（不入库）
  *.bat                 启动与诊断入口
```

## 开源协议

本项目以 [MIT License](LICENSE) 发布。

使用的第三方组件遵循各自协议：PaddleClas / PaddlePaddle（Apache-2.0）、OpenCV（Apache-2.0）、NumPy（BSD）、websockets（BSD）、pySerial（BSD）、Python（PSF License）。
