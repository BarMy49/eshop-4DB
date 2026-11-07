# Usage: run from any directory after installing dependencies; requires Python in .venv.
Set-Location $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    Write-Error 'Virtual environment not found. Follow README.md installation steps first.'
    exit 1
}
& $python -m eshop.app
exit $LASTEXITCODE
