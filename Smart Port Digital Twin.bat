@echo off
rem Smart Port Digital Twin - local desktop launcher (Tkinter). Double-click to start.
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo The Python environment .venv is missing. Create it first: see README.md, "Local setup".
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" "launcher\smart_port_launcher.py"
