@echo off
echo Installing MetaTrader 5 Dashboard dependencies...
echo.
rem `py`/`python` default to 3.15 here (no MetaTrader5 wheel): install into 3.14.
py -3.14 -m pip install -r requirements.txt
echo.
echo Installation complete!
pause

