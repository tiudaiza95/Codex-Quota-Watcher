@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

if exist "C:\Python314\pythonw.exe" (
    start "" "C:\Python314\pythonw.exe" "%~dp0codex_watcher_gui.py" %*
    exit /b 0
)

where pythonw >nul 2>&1
if not errorlevel 1 (
    start "" pythonw "%~dp0codex_watcher_gui.py" %*
    exit /b 0
)

python "%~dp0codex_watcher_gui.py" %*
