@echo off
start /min "EF_API" cmd /c "cd /d D:\Downloads\MetaTrader Dash\edgefinder-clone && py -u -m uvicorn api.main:app --host 127.0.0.1 --port 8174"
start /min "EF_WEB" cmd /c "cd /d D:\Downloads\MetaTrader Dash\edgefinder-clone && npx vite preview --host 127.0.0.1 --port 5174"
start /min "MT5_API" cmd /c "cd /d D:\Downloads\MetaTrader Dash && py -u -m uvicorn api.main:app --host 127.0.0.1 --port 8000"
start /min "MT5_WEB" cmd /c "cd /d D:\Downloads\MetaTrader Dash && npx vite preview --host 127.0.0.1 --port 5173"
