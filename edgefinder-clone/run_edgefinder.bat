@echo off
setlocal
cd /d "%~dp0"
title EdgeFinder launcher

rem ---- Prerequisites ----
where py >nul 2>&1
if errorlevel 1 goto no_python
where npm >nul 2>&1
if errorlevel 1 goto no_npm

rem ---- Backend dependencies: first run only ----
py -c "import fastapi, uvicorn, dotenv" >nul 2>&1
if errorlevel 1 goto pip_install
goto deps_check
:pip_install
echo Installing backend dependencies...
py -m pip install -r requirements.txt
if errorlevel 1 goto pip_failed
:deps_check

rem ---- Frontend dependencies: first run only ----
rem Check for local vite specifically: npm must never silently resolve from a
rem parent folder's node_modules, or the wrong app/build can be served.
if exist node_modules\.bin\vite.cmd goto deps_done
echo Installing frontend dependencies...
call npm install
if errorlevel 1 goto npm_failed
if not exist node_modules\.bin\vite.cmd goto npm_failed
:deps_done

rem ==== Refresh worker: the single writer of data/ (bars, releases, contracts) ====
if not exist logs mkdir logs
rem The API is read-only on disk; refresh runs in this detached process.
py -c "import json,datetime,pathlib,ctypes; p=pathlib.Path('data/store/refresh_worker_status.json'); d=json.loads(p.read_text(encoding='utf-8')); age=(datetime.datetime.now(datetime.timezone.utc)-datetime.datetime.fromisoformat(d['updated_at'])).total_seconds(); h=ctypes.windll.kernel32.OpenProcess(0x1000,False,int(d['pid'])); assert h and age<30; ctypes.windll.kernel32.CloseHandle(h)" >nul 2>&1
if not errorlevel 1 goto worker_ready
start "EdgeFinder Worker" /min cmd /c "py -u -m jobs.refresh_worker 1>logs/edgefinder_worker.stdout.log 2>&1"
:worker_ready

rem ==== API on 127.0.0.1:8174 ====
netstat -ano | findstr ":8174" | findstr "LISTENING" >nul
if errorlevel 1 goto start_api
py -c "import json,urllib.request; assert json.load(urllib.request.urlopen('http://127.0.0.1:8174/health', timeout=2)).get('ok')" >nul 2>&1
if errorlevel 1 goto port_conflict
echo Reusing an already-running EdgeFinder API on 8174.
goto api_ready

:start_api
rem Child windows inherit this console's working directory: no cd and no
rem nested quotes here, because nested quoting breaks on paths with spaces.
start "EdgeFinder API" /min cmd /c "py -u -m uvicorn api.main:app --host 127.0.0.1 --port 8174 --loop asyncio:SelectorEventLoop 1>logs/edgefinder_api.stdout.log 2>&1"

for /l %%N in (1,1,60) do (
  py -c "import json,urllib.request; assert json.load(urllib.request.urlopen('http://127.0.0.1:8174/health', timeout=1)).get('ok')" >nul 2>&1
  if not errorlevel 1 goto api_ready
  timeout /t 1 /nobreak >nul
)
goto api_failed

:api_ready
rem ==== UI on 127.0.0.1:5174 ====
netstat -ano | findstr ":5174" | findstr "LISTENING" >nul
if errorlevel 1 goto start_web
echo Reusing an already-running UI on 5174.
goto web_ready

:start_web
start "EdgeFinder Web" /min cmd /c "npm run dev -- --host 127.0.0.1 1>logs/edgefinder_web.log 2>&1"
timeout /t 5 /nobreak >nul

:web_ready
start "" "http://127.0.0.1:5174"
echo.
echo EdgeFinder is running:
echo   Worker (store writer)          - log: logs/edgefinder_worker.log
echo   API  http://127.0.0.1:8174  - log: logs/edgefinder_api.log
echo   UI   http://127.0.0.1:5174  - log: logs/edgefinder_web.log
echo Close the minimized windows EdgeFinder Worker, API and Web to stop.
timeout /t 10 >nul
exit /b 0

:no_python
echo Python launcher not found. Install Python 3.12+ from python.org.
pause
exit /b 1

:no_npm
echo npm not found. Install Node.js LTS from nodejs.org.
pause
exit /b 1

:pip_failed
echo Failed to install backend dependencies. Check your Python/pip setup.
pause
exit /b 1

:npm_failed
echo Failed to install frontend dependencies. See npm output above.
pause
exit /b 1

:port_conflict
echo Port 8174 is in use by another program. Close it or change the port.
pause
exit /b 1

:api_failed
echo EdgeFinder API failed to become ready. See edgefinder_api.log.
start "EdgeFinder API log" notepad "%~dp0logs\edgefinder_api.log"
pause
exit /b 1
