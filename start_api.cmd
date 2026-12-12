@echo off
rem Single source of truth for the uvicorn launch command (Windows).
rem Args: %1=port (default 8000)  %2=workdir subdir relative to this script (default: script dir itself)
rem The SelectorEventLoop flag is mandatory on Windows: uvicorn's default
rem ProactorEventLoop permanently closes the listening socket when a client
rem resets during accept (WinError 64 zombie API). See run_dashboard.bat.
setlocal
set "PORT=%~1"
if "%PORT%"=="" set "PORT=8000"
if not "%~2"=="" cd /d "%~dp0%~2"
py -3.14 -u -m uvicorn api.main:app --host 127.0.0.1 --port %PORT% --loop asyncio:SelectorEventLoop
