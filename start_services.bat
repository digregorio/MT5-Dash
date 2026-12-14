@echo off
setlocal
cd /d "%~dp0"
rem Interpreter pinned to 3.14: `py`/`python` default to 3.15 here (no deps, no
rem MetaTrader5 wheel). Paths are relative to this repo, not the old D:\ copy.
set "PY_EXE=py -3.14"
start /min "EF_API" cmd /c "cd /d "%~dp0" && call start_api.cmd 8174 edgefinder-clone"
start /min "EF_WEB" cmd /c "cd /d "%~dp0edgefinder-clone" && npx vite preview --host 127.0.0.1 --port 5174"
rem MT5_API needs --loop asyncio:SelectorEventLoop on Windows (see run_dashboard.bat: ProactorEventLoop stops listening on WinError 64).
start /min "MT5_API" cmd /c "cd /d "%~dp0" && call start_api.cmd 8000"
start /min "MT5_WEB" cmd /c "cd /d "%~dp0" && call npm run build && npx vite preview --host 127.0.0.1 --port 5173"
