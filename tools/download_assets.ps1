# 下载 PP-ShiTuV2 推理所需的最小文件集 + 预训练模型
# 只取 PaddleClas 的推理脚本，不引入训练侧代码。
# 所有文件只写入 ai-scale-bridge 目录内。

$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Root = Split-Path -Parent $PSScriptRoot
$Dl   = Join-Path $Root 'tools\downloads'
New-Item -ItemType Directory -Force -Path $Dl | Out-Null

# ---------- 1. PaddleClas 推理脚本 ----------
# 仓库里的 deploy/ 目录，在本地摆成 paddleclas/deploy/，
# 与脚本内部的 from paddleclas.deploy.xxx 引用保持一致。
$base  = 'https://gitee.com/paddlepaddle/PaddleClas/raw/release/2.5/deploy'
$dest  = Join-Path $Root 'PaddleClas\paddleclas\deploy'

$files = @(
    'python/predict_system.py',
    'python/predict_rec.py',
    'python/predict_det.py',
    'python/preprocess.py',
    'python/postprocess.py',
    'utils/__init__.py',
    'utils/config.py',
    'utils/logger.py',
    'utils/predictor.py',
    'utils/get_image_list.py',
    'utils/draw_bbox.py',
    'configs/inference_general.yaml'
)

foreach ($f in $files) {
    $out = Join-Path $dest ($f -replace '/', '\')
    if (Test-Path $out) { continue }
    New-Item -ItemType Directory -Force -Path (Split-Path $out -Parent) | Out-Null
    try {
        Invoke-WebRequest -Uri "$base/$f" -OutFile $out -UseBasicParsing -TimeoutSec 90
        Write-Host "ok  $f ($((Get-Item $out).Length) bytes)"
    } catch {
        Write-Host "miss $f : $($_.Exception.Message)"
    }
}

# ---------- 2. 预训练模型 ----------
$Models = Join-Path $Root 'models'
New-Item -ItemType Directory -Force -Path $Models | Out-Null

$modelList = @(
    @{ Name = 'det'; Url = 'https://paddle-imagenet-models-name.bj.bcebos.com/dygraph/rec/models/inference/picodet_PPLCNet_x2_5_mainbody_lite_v1.0_infer.tar' },
    @{ Name = 'rec'; Url = 'https://paddle-imagenet-models-name.bj.bcebos.com/dygraph/rec/models/inference/PP-ShiTuV2/general_PPLCNetV2_base_pretrained_v1.0_infer.tar' }
)

foreach ($m in $modelList) {
    $tar = Join-Path $Dl ($m.Name + '.tar')
    if (-not (Test-Path $tar)) {
        Write-Host "model $($m.Name) downloading..."
        try {
            Invoke-WebRequest -Uri $m.Url -OutFile $tar -UseBasicParsing -TimeoutSec 900
        } catch {
            Write-Host "  model $($m.Name) fail: $($_.Exception.Message)"
            continue
        }
    }
    Write-Host "extract $($m.Name) ($((Get-Item $tar).Length) bytes)"
    & tar.exe -xf $tar -C $Models
}

Write-Host '--- models ---'
Get-ChildItem $Models -ErrorAction SilentlyContinue | Select-Object Name
Write-Host 'ASSETS DONE'
