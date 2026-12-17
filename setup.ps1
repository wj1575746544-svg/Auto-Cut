#Requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$InstallRoot,
    [switch]$SmokeTest
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
if ($env:OS -ne 'Windows_NT') {
    throw '此脚本适用于 Windows。'
}
if ($PSVersionTable.PSVersion.Major -eq 5) {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    Add-Type -AssemblyName System.IO.Compression.FileSystem
}

$InstallRoot = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($InstallRoot)
$sourceRoot = [IO.Path]::GetFullPath($PSScriptRoot).TrimEnd('\')
if ($InstallRoot.TrimEnd('\').Equals($sourceRoot, [StringComparison]::OrdinalIgnoreCase) -or
    $InstallRoot.StartsWith($sourceRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw '请指定仓库外的 -InstallRoot。'
}
for ($parent = [IO.DirectoryInfo]::new($InstallRoot); $null -ne $parent; $parent = $parent.Parent) {
    if (Test-Path -LiteralPath (Join-Path $parent.FullName '.git')) {
        throw '请指定仓库外的 -InstallRoot。'
    }
    if ($parent.Exists -and ($parent.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw '安装目录及其上级目录须为实体目录。'
    }
}

$toolRoot = Join-Path $InstallRoot '.autocut-tools'
$pythonHome = Join-Path $toolRoot 'python-3.13.17'
$portablePython = Join-Path $pythonHome 'python.exe'
$ffmpegHome = Join-Path $toolRoot 'ffmpeg'
$ffmpegBin = Join-Path $ffmpegHome 'bin'
$venvRoot = Join-Path $InstallRoot '.venv'
$venvPython = Join-Path $venvRoot 'Scripts\python.exe'
foreach ($folder in $toolRoot, $venvRoot) {
    if ((Test-Path -LiteralPath $folder) -and
        ((Get-Item -LiteralPath $folder -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "工具和虚拟环境目录须为实体目录：$folder"
    }
}

function Test-Executable([string]$Executable, [string[]]$Arguments) {
    try {
        & $Executable @Arguments 2>$null | Out-Null
        return $LASTEXITCODE -eq 0
    } catch {
        return $false
    }
}

function Find-Python {
    $candidates = @($portablePython)
    $candidates += @(Get-Command python.exe, python3.exe -CommandType Application -All -ErrorAction SilentlyContinue |
        Where-Object { $_.Source -notlike '*\Microsoft\WindowsApps\*' } |
        Select-Object -ExpandProperty Source)
    $launcher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue
    if ($launcher) {
        foreach ($line in (& $launcher.Source -0p 2>$null)) {
            if ($line -match '^\s*-\S+\s+\*?\s*(.+\.exe)\s*$') {
                $candidates += $Matches[1]
            }
        }
    }
    foreach ($candidate in ($candidates | Select-Object -Unique)) {
        if ((Test-Path -LiteralPath $candidate -PathType Leaf) -and
            (Test-Executable $candidate @('-I', '-c', 'import sys, venv; raise SystemExit(sys.version_info < (3, 10))'))) {
            return $candidate
        }
    }
}

function Install-Archive([string]$Name, [string[]]$Urls, [string]$Sha256, [string]$PackageFolder, [string]$Destination) {
    if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64' -and $env:PROCESSOR_ARCHITEW6432 -ne 'AMD64') {
        throw "$Name 的便携下载适用于 Windows x64。请先为本机架构安装对应工具，再重新运行。"
    }
    if (Test-Path -LiteralPath $Destination) {
        throw "$Name 的缓存目录存在但不可用。请移走 $Destination 后重试。"
    }

    $rootPath = (Resolve-Path -LiteralPath $toolRoot).Path.TrimEnd('\') + '\'
    $stagePath = [IO.Path]::GetFullPath((Join-Path $toolRoot ('.install-' + [guid]::NewGuid().ToString('N'))))
    $destinationPath = [IO.Path]::GetFullPath($Destination)
    foreach ($path in $stagePath, $destinationPath) {
        if (-not $path.StartsWith($rootPath, [StringComparison]::OrdinalIgnoreCase)) {
            throw "安装路径不在指定的工具目录内：$path"
        }
    }
    [IO.Directory]::CreateDirectory($stagePath) | Out-Null
    try {
        $zip = Join-Path $stagePath 'package.zip'
        $downloaded = $false
        foreach ($url in $Urls) {
            try {
                Write-Host "下载 $Name..."
                Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $zip -TimeoutSec 180
                $stream = [IO.File]::OpenRead($zip)
                $hasher = [Security.Cryptography.SHA256]::Create()
                try {
                    $actualHash = [BitConverter]::ToString($hasher.ComputeHash($stream)).Replace('-', '')
                } finally {
                    $hasher.Dispose()
                    $stream.Dispose()
                }
                if ($actualHash -ne $Sha256) {
                    throw 'SHA-256 校验失败。'
                }
                $downloaded = $true
                break
            } catch {
                Write-Warning "$url - $($_.Exception.Message)"
            }
        }
        if (-not $downloaded) {
            throw "无法下载并校验 $Name。请检查网络后重试。"
        }
        $extracted = Join-Path $stagePath 'extracted'
        [IO.Compression.ZipFile]::ExtractToDirectory($zip, $extracted)
        $sourcePath = [IO.Path]::GetFullPath((Join-Path $extracted $PackageFolder))
        if (-not $sourcePath.StartsWith($stagePath + '\', [StringComparison]::OrdinalIgnoreCase)) {
            throw "压缩包目录无效：$PackageFolder"
        }
        [IO.Directory]::Move($sourcePath, $destinationPath)
    } finally {
        Remove-Item -LiteralPath $stagePath -Recurse -Force
    }
}

function Test-MediaTools {
    foreach ($name in 'ffmpeg.exe', 'ffprobe.exe') {
        $tool = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue
        if (-not $tool -or -not (Test-Executable $tool.Source @('-version'))) {
            return $false
        }
    }
    return $true
}

[IO.Directory]::CreateDirectory($toolRoot) | Out-Null
$lock = [IO.File]::Open((Join-Path $toolRoot 'setup.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
try {
    if (-not (Test-Path -LiteralPath $venvRoot)) {
        $python = Find-Python
        if (-not $python) {
            $pythonPackage = @{
                Name = 'Python 3.13.17'
                Urls = @('https://api.nuget.org/v3-flatcontainer/python/3.13.17/python.3.13.17.nupkg')
                Sha256 = 'DCE409744B088F94C6E37BA41F8100C384C27E029E843237364C602D30D475E5'
                PackageFolder = 'tools'
                Destination = $pythonHome
            }
            Install-Archive @pythonPackage
            $python = $portablePython
        }
        & $python -m venv $venvRoot
        if ($LASTEXITCODE -ne 0) { throw '创建 Auto-Cut 虚拟环境失败。' }
    }
    if (-not (Test-Executable $venvPython @('-I', '-c', 'import sys; raise SystemExit(sys.version_info < (3, 10) or sys.prefix == sys.base_prefix)'))) {
        throw "虚拟环境不可用或 Python 版本低于 3.10。请移走 $venvRoot 后重试。"
    }

    if (-not (Test-MediaTools)) {
        if (-not (Test-Path -LiteralPath $ffmpegBin -PathType Container)) {
            $ffmpegPackage = @{
                Name = 'FFmpeg 9.0.2'
                Urls = @(
                    'https://www.gyan.dev/ffmpeg/builds/packages/ffmpeg-9.0.2-essentials_build.zip',
                    'https://github.com/GyanD/codexffmpeg/releases/download/9.0.2/ffmpeg-9.0.2-essentials_build.zip'
                )
                Sha256 = '60f467265b1e312373dbcd92200c2618a74850f98d3d078e94296bb3fa2047ba'
                PackageFolder = 'ffmpeg-9.0.2-essentials_build'
                Destination = $ffmpegHome
            }
            Install-Archive @ffmpegPackage
        }
        $env:Path = "$ffmpegBin;$env:Path"
        if (-not (Test-MediaTools)) { throw "无法运行 $ffmpegBin 中的 FFmpeg 和 ffprobe。" }
    }

    $stage = Join-Path $toolRoot ('.build-' + [guid]::NewGuid().ToString('N'))
    if (-not ([IO.Path]::GetFullPath($stage).StartsWith($toolRoot.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase))) {
        throw '构建目录须在指定的工具目录内。'
    }
    [IO.Directory]::CreateDirectory($stage) | Out-Null
    try {
        foreach ($name in 'pyproject.toml', 'README.md', 'auto_cut') {
            Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $stage -Recurse
        }
        & $venvPython -m pip --cache-dir (Join-Path $toolRoot 'pip-cache') install "$stage[draft]"
        if ($LASTEXITCODE -ne 0) { throw '安装 Auto-Cut 或 Python 包失败。' }
    } finally {
        Remove-Item -LiteralPath $stage -Recurse -Force
    }
    & $venvPython -m pip check
    if ($LASTEXITCODE -ne 0) { throw 'Python 包依赖检查失败。' }
    & (Join-Path $venvRoot 'Scripts\auto-cut.exe') doctor
    if ($LASTEXITCODE -ne 0) { throw 'Auto-Cut 环境检查失败。' }

    if ($SmokeTest) {
        & $venvPython -B -X utf8 (Join-Path $PSScriptRoot 'tests\smoke.py')
        if ($LASTEXITCODE -ne 0) { throw '本地草稿流程测试失败。' }
    }
    Write-Host "Auto-Cut 已就绪。命令入口为 $(Join-Path $venvRoot 'Scripts\auto-cut.exe')。"
} finally {
    $lock.Dispose()
}
