# 安装收银机运行时：Python 3.8.10 绿色版 + 全部依赖
#
# 为什么用 3.8 而不是 3.11：
#   Python 3.9+ 的 python3xx.dll 依赖 api-ms-win-core-path-l1-1-0.dll，
#   该文件只存在于 Windows 8 及以上系统。Windows 7 上即使装了 UCRT 补丁也没有，
#   表现为启动时提示"计算机中丢失 api-ms-win-core..."。
#   3.8.10 是最后一个官方支持 Windows 7 的版本。
#
# 用法：powershell -ExecutionPolicy Bypass -File tools\setup_runtime.ps1
# 所有文件只写入 ai-scale-bridge 目录内，不修改系统环境。

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Root  = Split-Path -Parent $PSScriptRoot
$PyDir = Join-Path $Root 'runtime\python'
$Cache = Join-Path $Root 'tools\wheels38'
$Site  = Join-Path $PyDir 'Lib\site-packages'
New-Item -ItemType Directory -Force -Path $Cache, $PyDir | Out-Null

# ---------------- 1. Python 3.8.10 embed ----------------
$needInstall = $true
$pyExe = Join-Path $PyDir 'python.exe'
if (Test-Path $pyExe) {
    try {
        $v = & $pyExe -c "import sys;print('%d.%d'%sys.version_info[:2])" 2>$null
        if ("$v".Trim() -eq '3.8') { $needInstall = $false }
    } catch { }
}
if ($needInstall) {
    Write-Host '[python] 正在安装 Python 3.8.10 (Windows 7 兼容版)'
    Get-ChildItem $PyDir -Force -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    $zip = Join-Path $Cache 'python-3.8.10-embed-amd64.zip'
    if (-not (Test-Path $zip)) {
        $urls = @(
            'https://mirrors.huaweicloud.com/python/3.8.10/python-3.8.10-embed-amd64.zip',
            'https://registry.npmmirror.com/-/binary/python/3.8.10/python-3.8.10-embed-amd64.zip'
        )
        foreach ($u in $urls) {
            try {
                Invoke-WebRequest -Uri $u -OutFile $zip -UseBasicParsing -TimeoutSec 300
                break
            } catch { Write-Host "  fail $u" }
        }
    }
    Expand-Archive -Path $zip -DestinationPath $PyDir -Force
}
New-Item -ItemType Directory -Force -Path $Site | Out-Null

# embed 版默认禁用 site，不启用的话装进去的包不会被导入
$pth = Get-ChildItem $PyDir -Filter '*._pth' -ErrorAction SilentlyContinue | Select-Object -First 1
if ($pth) {
    $lines = @(Get-Content $pth.FullName)
    $lines = $lines -replace '^#import site', 'import site'
    if ($lines -notcontains 'Lib\site-packages') { $lines += 'Lib\site-packages' }
    Set-Content -Path $pth.FullName -Value $lines -Encoding ascii
}

# ---------------- 2. 依赖 wheel ----------------
function Install-Wheel {
    param([string]$Pkg, [string]$Pattern)
    $existing = Get-ChildItem $Cache -Filter '*.whl' -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match $Pattern } | Select-Object -First 1
    if (-not $existing) {
        $idxUrl = "https://pypi.tuna.tsinghua.edu.cn/simple/$Pkg/"
        $idx = Invoke-WebRequest -Uri $idxUrl -UseBasicParsing -TimeoutSec 120
        $m = [regex]::Matches($idx.Content, 'href="([^"]*' + $Pattern + '[^"]*)"', 'IgnoreCase')
        if ($m.Count -eq 0) {
            Write-Host "  !! $Pkg 没有匹配 $Pattern 的 wheel，跳过"
            return
        }
        $href = $m[0].Groups[1].Value.Split('#')[0]
        $uri = New-Object System.Uri((New-Object System.Uri($idxUrl)), $href)
        $file = Join-Path $Cache ([System.IO.Path]::GetFileName($uri.AbsolutePath))
        if (-not (Test-Path $file)) {
            Invoke-WebRequest -Uri $uri.AbsoluteUri -OutFile $file -UseBasicParsing -TimeoutSec 900
        }
        $existing = Get-Item $file
    }
    $zip = Join-Path $Cache '_x.zip'
    Copy-Item $existing.FullName $zip -Force
    Expand-Archive -Path $zip -DestinationPath $Site -Force
    Remove-Item $zip -Force
    Write-Host "  ok $($existing.Name)"
}

# 版本锁定说明：
#   numpy 必须 1.24.4 —— 1.26 起不再支持 Python 3.8
#   paddlepaddle 2.6.2 —— 支持 3.8~3.12，与 PaddleClas 2.5 配套
#   protobuf 3.20.3 —— 4.x 与 paddle 旧版 pb2 描述符不兼容
#   不使用 faiss —— OpenMP 运行库与 paddle 冲突，检索已改为 numpy 精确匹配
$pkgs = @(
    @('numpy',             'numpy-1\.24\.4-cp38-cp38-win_amd64\.whl'),
    @('pillow',            'pillow-10\.4\.0-cp38-cp38-win_amd64\.whl'),
    @('six',               'six-1\.16\.0-py2\.py3-none-any\.whl'),
    @('opt-einsum',        'opt_einsum-3\.4\.0-py3-none-any\.whl'),
    @('astor',             'astor-0\.8\.1-[^"/]*\.whl'),
    @('decorator',         'decorator-5\.1\.1-py3-none-any\.whl'),
    @('pyyaml',            'pyyaml-6\.0\.2-cp38-cp38-win_amd64\.whl'),
    @('pyserial',          'pyserial-3\.5-py2\.py3-none-any\.whl'),
    @('opencv-python',     'opencv_python-4\.10\.0\.84-cp37-abi3-win_amd64\.whl'),
    @('packaging',         'packaging-24\.2-py3-none-any\.whl'),
    @('protobuf',          'protobuf-3\.20\.3-py2\.py3-none-any\.whl'),
    @('setuptools',        'setuptools-69\.5\.1-py3-none-any\.whl'),
    @('certifi',           'certifi-2024\.8\.30-py3-none-any\.whl'),
    @('idna',              'idna-3\.10-py3-none-any\.whl'),
    @('sniffio',           'sniffio-1\.3\.1-py3-none-any\.whl'),
    @('h11',               'h11-0\.14\.0-py3-none-any\.whl'),
    @('typing-extensions', 'typing_extensions-4\.12\.2-py3-none-any\.whl'),
    @('anyio',             'anyio-4\.6\.0-py3-none-any\.whl'),
    @('httpcore',          'httpcore-1\.0\.6-py3-none-any\.whl'),
    @('httpx',             'httpx-0\.27\.2-py3-none-any\.whl'),
    @('tqdm',              'tqdm-4\.66\.5-py3-none-any\.whl'),
    @('websockets',        'websockets-12\.0-py3-none-any\.whl'),
    @('paddlepaddle',      'paddlepaddle-2\.6\.2-cp38-cp38-win_amd64\.whl')
)

foreach ($p in $pkgs) {
    Write-Host "[$($p[0])]"
    Install-Wheel $p[0] $p[1]
}

Write-Host 'ALL DONE'
