@echo off
cd /d "%~dp0"
if exist "%~dp0DesktopTodo.exe" goto release
if not exist "%~dp0桌面日程.exe" goto python
start "" "%~dp0桌面日程.exe"
exit /b
:release
start "" "%~dp0DesktopTodo.exe"
exit /b
:python
where pythonw.exe >nul 2>nul
if errorlevel 1 goto fallback
start "" pythonw.exe "%~dp0start.pyw"
exit /b
:fallback
pyw -3 "%~dp0start.pyw"
if not errorlevel 1 exit /b
echo Please install Python 3.10 or later.
pause
