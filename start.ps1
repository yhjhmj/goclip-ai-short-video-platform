$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $runner = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $runner)) {
        python -m venv .venv
        if ($LASTEXITCODE) { throw 'Could not create virtual environment' }
    }
    & $runner -c "import importlib.util as u; raise SystemExit(not all(u.find_spec(n) for n in ('fastapi','uvicorn','alembic','orjson','imageio_ffmpeg','qdrant_client')))"
    if ($LASTEXITCODE) {
        & $runner -m pip install -r requirements-dev.txt
        if ($LASTEXITCODE) { throw 'Dependency installation failed' }
    }
    & $runner -m uvicorn goclip.main:app --host 127.0.0.1 --port 8080
    if ($LASTEXITCODE) { throw 'GoClip failed to start' }
} finally { Pop-Location }
