@echo off
setlocal
set "ROOT=%~dp0"
set "LAUNCHER=%ROOT%desktop\out\ShortsStudio.exe"

if not exist "%LAUNCHER%" (
    echo [ShortsStudio] Compiling desktop launcher...
    powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT%desktop\build-desktop.ps1"
    if errorlevel 1 (
        echo [ShortsStudio] Failed to compile launcher.
        pause
        exit /b 1
    )
)

start "" "%LAUNCHER%" %*
endlocal
