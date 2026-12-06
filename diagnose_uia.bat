@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

python --version >nul 2>&1
if errorlevel 1 (
    echo [LOI] Khong tim thay Python trong PATH.
    pause
    exit /b 1
)

echo ============================================================
echo   CHAN DOAN TOAN BO UIA TREE CUA CODEX DESKTOP (--dump-uia)
echo ============================================================
echo.
python codex_quota_watcher.py --dump-uia %*
echo.
pause
