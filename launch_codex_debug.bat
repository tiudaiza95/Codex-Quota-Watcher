@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo ============================================================
echo   MO CODEX DESKTOP KEM ACCESSIBILITY VA CDP PORT 9222
echo ============================================================
echo.

set "CODEX_EXE=%LOCALAPPDATA%\Microsoft\WindowsApps\chatgpt-desktop.exe"
if not exist "%CODEX_EXE%" (
    for /f "usebackq delims=" %%I in (`powershell -NoProfile -Command "$p=(Get-AppxPackage OpenAI.Codex | Select-Object -First 1).InstallLocation; if($p){Join-Path $p 'app\ChatGPT.exe'}"`) do (
        set "CODEX_EXE=%%I"
    )
)

if not exist "%CODEX_EXE%" (
    echo [LOI] Khong tim thay file thuc thi Codex Desktop / ChatGPT.exe.
    pause
    exit /b 1
)

echo Tim thay Codex Desktop: "%CODEX_EXE%"
echo.

tasklist /FI "IMAGENAME eq ChatGPT.exe" 2>nul | find /I "ChatGPT.exe" >nul
if not errorlevel 1 (
    echo [CANH BAO] Codex Desktop dang chay.
    echo Chromium chi nhan co --force-renderer-accessibility va --remote-debugging-port=9222 khi khoi dong phien moi.
    choice /C YN /M "Dong Codex hien tai va mo lai kem co debug?"
    if errorlevel 2 (
        echo Da huy. Giu nguyen phien Codex hien tai.
        pause
        exit /b 0
    )
    taskkill /IM ChatGPT.exe /F >nul 2>&1
    timeout /t 2 /nobreak >nul
)

echo Dang mo Codex voi --force-renderer-accessibility --remote-debugging-port=9222 ...
start "" "%CODEX_EXE%" --force-renderer-accessibility --remote-debugging-port=9222

timeout /t 3 /nobreak >nul
powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:9222/json/version' -TimeoutSec 3; if ($r.StatusCode -eq 200) { Write-Host '[OK] CDP port 9222 da san sang!' -ForegroundColor Green; exit 0 } } catch { Write-Host '[CANH BAO] Chua thay port 9222 mo (app Store co the bo qua co CDP, watcher se dung UIA hoac OCR).' -ForegroundColor Yellow; exit 1 }"
echo.
pause
