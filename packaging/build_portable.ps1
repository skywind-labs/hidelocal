param(
    [switch]$SkipTests,
    [switch]$SkipZip,
    [string]$DistRoot = '',
    [string]$WorkRoot = '',
    [string]$ArchiveName = 'docmask-basic-0.2.1-windows-x64-portable.zip'
)
# Windows PowerShell 5.1 can turn native stderr progress lines into terminating
# errors when ErrorActionPreference is Stop. Check $LASTEXITCODE explicitly.
$ErrorActionPreference = 'Continue'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONUTF8 = '1'
$app = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $app

if (-not $SkipTests) {
    python -X utf8 -m pytest -q -p no:cacheprovider --disable-warnings
    if ($LASTEXITCODE -ne 0) {
        throw "pytest failed with exit code $LASTEXITCODE"
    }
    Push-Location -LiteralPath (Join-Path $app 'ui')
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) {
            throw "frontend build failed with exit code $LASTEXITCODE"
        }
    }
    finally {
        Pop-Location
    }
}

if ([string]::IsNullOrWhiteSpace($DistRoot)) { $DistRoot = Join-Path $app 'dist' }
if ([string]::IsNullOrWhiteSpace($WorkRoot)) { $WorkRoot = Join-Path $app 'build' }
$dist = $DistRoot
python -X utf8 -m PyInstaller --noconfirm --clean --log-level WARN --distpath $dist --workpath $WorkRoot (Join-Path $app 'packaging\docmask-basic.spec')
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
}
$bundle = Join-Path $dist 'docmask-basic'
if (-not (Test-Path -LiteralPath (Join-Path $bundle 'docmask-basic.exe'))) {
    throw 'Build did not produce docmask-basic.exe'
}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'PORTABLE_README.md') -Destination (Join-Path $bundle 'README-PORTABLE.md') -Force
$files = Get-ChildItem -LiteralPath $bundle -Recurse -File
$bytes = ($files | Measure-Object Length -Sum).Sum
Write-Host ("Built {0} files, {1} bytes ({2} MiB)" -f $files.Count, $bytes, [math]::Round($bytes / 1MB, 2))

if (-not $SkipZip) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = Join-Path $dist $ArchiveName
    if (Test-Path -LiteralPath $archive) {
        Remove-Item -LiteralPath $archive -Force
    }
    [System.IO.Compression.ZipFile]::CreateFromDirectory($bundle, $archive, [System.IO.Compression.CompressionLevel]::Optimal, $true)
    $zip = Get-Item -LiteralPath $archive
    $hash = Get-FileHash -LiteralPath $archive -Algorithm SHA256
    Write-Host ("Archive {0}: {1} bytes ({2} MiB) SHA256 {3}" -f $zip.Name, $zip.Length, [math]::Round($zip.Length / 1MB, 2), $hash.Hash.ToLowerInvariant())
}
