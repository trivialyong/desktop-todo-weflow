@echo off
cd /d "%~dp0"
if exist "%~dp0DesktopTodo.exe" (
  start "" "%~dp0DesktopTodo.exe"
  exit /b
)
if exist "%~dp0桌面日程.exe" (
  start "" "%~dp0桌面日程.exe"
  exit /b
)
echo DesktopTodo.exe was not found. Please restore the complete release folder.
pause
