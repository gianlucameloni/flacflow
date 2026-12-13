@echo off
setlocal
set "PYTHONUTF8=1"
set "FLACFLOW_STATIC=%~dp0frontend\dist"
set "FLACFLOW_SAMPLE_SCRIPT=%~dp0scripts\make_samples.py"
set /p FLACFLOW_VERSION=<"%~dp0VERSION"
set "UV_PROJECT_ENVIRONMENT=%~dp0backend\.venv"
uv run --project "%~dp0backend" --frozen --no-dev python -m flacflow %*
exit /b %errorlevel%
