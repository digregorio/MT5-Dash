@echo off
setlocal
cd /d "%~dp0"
rem Pin the interpreter. `py`/`python` default to 3.15 on this machine, which has
rem no dependencies and no MetaTrader5 wheel; the project stack lives in 3.14.
set "PY_EXE=py -3.14"
%PY_EXE% -c "import sys" >nul 2>&1 || (echo Python 3.14 not found. Install Python 3.14 from python.org.&pause&exit /b 1)
%PY_EXE% -c "import dotenv, MetaTrader5, fastapi, uvicorn" >nul 2>&1 || (echo Python 3.14 dependencies missing. Run install_dependencies.bat first.&pause&exit /b 1)
where npm >nul 2>&1 || (echo npm not found.&pause&exit /b 1)
if not exist "node_modules" call npm install
if errorlevel 1 goto failed

rem ALWAYS rebuild the frontend before serving: vite preview serves dist/ as-is,
rem so a stale dist/ is how "my fix still doesn't work" happens (the running
rem dashboard keeps showing the old bundle). The hash in dist/assets changes
rem on every successful build — it is the freshness proof.
echo Building frontend (npm run build)...
call npm run build
if errorlevel 1 goto failed
rem Freshness proof: the newest dist asset must be newer than this script started.
for /f %%H in ('powershell -NoProfile -Command "(Get-ChildItem dist\assets -File | Sort-Object LastWriteTime -Descending | Select-Object -First 1).LastWriteTime.ToString('yyyyMMddHHmmss')"') do set BUNDLE_TS=%%H
echo Frontend bundle built at %BUNDLE_TS%.

rem Single-instance guard: double-clicking this file used to start a second MT5
rem worker that fought the first one over the bridge (blinking snapshots).
rem Exit codes: 0 = owner alive (skip), 1 = no owner file (start), 2 = stale (start).
%PY_EXE% -c "import os,sys; p=r'data/operational_bridge/worker.owner'; pid=int(open(p,encoding='utf-8').read().strip()); import ctypes; k=ctypes.WinDLL('kernel32',use_last_error=True); h=k.OpenProcess(0x1000,False,pid); e=ctypes.c_ulong(); alive=bool(h and k.GetExitCodeProcess(h,ctypes.byref(e)) and e.value==259); (k.CloseHandle(h) if h else None); sys.exit(0 if alive else 2)" >nul 2>&1
if errorlevel 2 goto worker_start
if errorlevel 1 goto worker_start
goto worker_running
:worker_start
start "MT5 Operational Worker" /min cmd /c "cd /d "%~dp0" && %PY_EXE% -u -m services.operational_worker 1>worker.log 2>&1"
goto worker_started
:worker_running
echo MT5 Operational Worker already running (worker.owner is alive) - skipping duplicate worker.
:worker_started
rem Cold-start budget: a cold MetaTrader5.initialize() can hold the worker for
rem well over a minute (terminal launch/login/update) and the 5 s guard in
rem mt5_service does not fire while the native call holds the GIL. 60 tries
rem (~70 s) lost that race on 2026-12-02 23:57 and aborted before the API/web
rem were started, leaving the dashboard pointing at a dead 127.0.0.1:8000.
rem Wait up to ~4 min; the worker publishes MT5_UNAVAILABLE and the poll loop
rem retries, so a late snapshot is still a healthy boot.
for /l %%N in (1,1,180) do (
  %PY_EXE% -c "import json,time; p='data/operational_bridge/snapshot.json'; d=json.load(open(p,encoding='utf-8')); assert time.time()-float(d.get('published_at') or 0) < 90; assert d.get('state') in ('MONITORING','DEGRADED','MT5_UNAVAILABLE')" >nul 2>&1 && goto worker_ready
  timeout /t 1 /nobreak >nul
)
echo Worker failed to publish a snapshot after ~4 min. See worker.log.
start "Worker log" notepad "%~dp0worker.log"
pause
exit /b 1

:worker_ready
rem Zombie guard: a uvicorn whose console window was closed (Ctrl+C) can stay
rem alive without listening on 8000 and holding api.log open, which silently
rem blocks every later API start (the new uvicorn cannot redirect/bind, the
rem health loop below times out, and this bat sits at `pause` minimized).
rem Reuse an already-healthy API; otherwise kill stale uvicorn processes by
rem command line (a port-based kill misses a non-listening zombie) and wait.
%PY_EXE% -c "import json,urllib.request; d=json.load(urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)); assert d.get('bridge_only') is True" >nul 2>&1 && goto api_ready
powershell -NoProfile -Command "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -like '*uvicorn api.main:app*' -and $_.CommandLine -like '*--port 8000*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
timeout /t 2 /nobreak >nul
rem The API MUST run on the SelectorEventLoop. The ProactorEventLoop (uvicorn's
rem default on Windows) closes the listening socket for good when a client resets
rem a connection mid-accept (api.log: "Accept failed on a socket", WinError 64):
rem the process stays alive but nothing listens on 8000, so the dash shows
rem "Falha na API" until the API is restarted.
start "MT5 Console API" /min cmd /c "cd /d "%~dp0" && call start_api.cmd 8000 1>api.log 2>&1"
for /l %%N in (1,1,30) do (
  %PY_EXE% -c "import json,urllib.request; d=json.load(urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=1)); assert d.get('bridge_only') is True" >nul 2>&1 && goto api_ready
  timeout /t 1 /nobreak >nul
)
echo API failed to become ready. See api.log.
start "API log" notepad "%~dp0api.log"
pause
exit /b 1

:api_ready
rem API watchdog: restarts the API only after sustained listener absence
rem (zombie API, WinError 64) - capped restarts/hour, never on mere slowness.
if not exist "logs" mkdir logs
start "MT5 API Watchdog" /min cmd /c "cd /d "%~dp0" && %PY_EXE% -u tools\api_watchdog.py --port 8000 1>>logs\watchdog.log 2>&1"
rem ICT/SMC alert worker: supervisor keeps it alive across transient failures
rem (bridge timeout, SQLite lock, network hiccup). Restart loop with back-off.
if not exist "logs" mkdir logs
start "ICT Alert Supervisor" /min cmd /c "cd /d "%~dp0" && %PY_EXE% -u -m services.ict.alert_worker_supervisor 1>logs\ict_alerts.log 2>&1"
rem ICT AI reviewer (Fase 3): separate process, reads ideas from SQLite, calls VyceAI, never touches MT5.
start "ICT AI Reviewer" /min cmd /c "cd /d "%~dp0" && %PY_EXE% -u -m services.ict.ai_reviewer 1>logs\ict_ai.log 2>&1"
rem Economic calendar: dedicated MT5-free job (weekly TTL + backoff). Never in the 60s hot loop.
start "Forensic Reconciliation" /min cmd /c "cd /d "%~dp0" && %PY_EXE% -u -m jobs.forensic_reconcile --loop 1>logs\forensic.log 2>&1"
start "Calendar Refresh" /min cmd /c "cd /d "%~dp0" && %PY_EXE% -u -m jobs.calendar_refresh --loop 1>logs\calendar.log 2>&1"
rem React/Vite dashboard - single source of truth (operacional, ICT/SMC, analise, contexto).
start "MT5 Dashboard Web" /min cmd /c "cd /d "%~dp0" && npx vite preview --host 127.0.0.1 --port 5173 --strictPort 1>web.log 2>&1"
timeout /t 3 /nobreak >nul
start "" "http://127.0.0.1:5173"
echo.
echo MT5 Dashboard is running:
echo   Worker MT5 (unico dono do MT5)      - log: worker.log
echo   API bridge-only  http://127.0.0.1:8000 - log: api.log
echo   ICT Alert Worker (read-only)         - log: logs\ict_alerts.log
echo   ICT AI Reviewer (Fase 3, read-only)  - log: logs\ict_ai.log
echo   Calendar Refresh (MT5-free, semanal)  - log: logs\calendar.log
echo   React Dashboard  http://127.0.0.1:5173 - log: web.log
timeout /t 4 >nul
exit /b 0

:failed
echo Failed to install frontend dependencies.
pause
exit /b 1
