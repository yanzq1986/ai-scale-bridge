# 把 ai-scale-bridge 打成收银机部署包（解压即用，无需安装任何环境）
# 用法：powershell -ExecutionPolicy Bypass -File tools\pack.ps1
$ErrorActionPreference = 'Stop'

$Root   = Split-Path -Parent $PSScriptRoot
$OutDir = Join-Path $Root 'dist'
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$ZipPath = Join-Path $OutDir 'AI-Scale-Bridge.zip'
if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem

# 构建缓存不进部署包
$excludeDirs = @('tools\wheels', 'tools\downloads', 'tools\selftest_gallery', 'tools\selftest_index', 'dist', 'logs')

$files = Get-ChildItem $Root -Recurse -File | Where-Object {
    $rel = $_.FullName.Substring($Root.Length + 1)
    $skip = ($rel -match '__pycache__') -or ($_.Extension -eq '.pyc')
    if (-not $skip) {
        foreach ($d in $excludeDirs) {
            if ($rel.StartsWith($d, [StringComparison]::OrdinalIgnoreCase)) { $skip = $true; break }
        }
    }
    -not $skip
}

Write-Host "files to pack: $($files.Count)"

$zip = [System.IO.Compression.ZipFile]::Open($ZipPath, 'Create')
try {
    $i = 0
    foreach ($f in $files) {
        $rel = $f.FullName.Substring($Root.Length + 1)
        # 统一用 / 作为分隔符，保证在其它平台也能正常解压
        $entryName = 'ai-scale-bridge/' + ($rel -replace '\\', '/')
        $entry = $zip.CreateEntry($entryName, [System.IO.Compression.CompressionLevel]::Optimal)
        $es = $entry.Open()
        $fs = [System.IO.File]::OpenRead($f.FullName)
        try { $fs.CopyTo($es) } finally { $fs.Dispose(); $es.Dispose() }
        $i++
        if ($i % 1000 -eq 0) { Write-Host "  $i ..." }
    }
} finally {
    $zip.Dispose()
}

# 空的 gallery / index 目录不会随文件进入 zip，这里补一个占位条目
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::Open($ZipPath, 'Update')
try {
    foreach ($d in @('gallery', 'index')) {
        $zip.CreateEntry("ai-scale-bridge/$d/") | Out-Null
    }
} finally { $zip.Dispose() }

Write-Host ("zip: {0}" -f $ZipPath)
Write-Host ("size: {0:N1} MB" -f ((Get-Item $ZipPath).Length / 1MB))
