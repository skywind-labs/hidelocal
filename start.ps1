Push-Location $PSScriptRoot
try {
    & python .\launcher.py @args
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
