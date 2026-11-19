@echo off
cd /d "%~dp0"
where py.exe >nul 2>nul
if errorlevel 1 goto python
py -3 -m pip install --target ".deps" -r requirements.txt
goto done
:python
python -m pip install --target ".deps" -r requirements.txt
:done
pause
