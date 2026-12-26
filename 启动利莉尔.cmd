@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONUTF8=1"
set "MODE="
if /i "%~1"=="--settings" set "MODE=--settings"
if exist ".runtime\Scripts\python.exe" goto runtime
call install_vc.cmd --check
if not errorlevel 1 goto python
call install_vc.cmd
if errorlevel 1 goto failed

:python
py -3.13 -I -c "import sys;sys.exit(sys.maxsize<2**32)" >nul 2>&1
if not errorlevel 1 goto launcher
python -I -c "import sys;sys.exit(sys.version_info[:2]!=(3,13) or sys.maxsize<2**32)" >nul 2>&1
if not errorlevel 1 goto local
echo 需要 Python 3.13 x64。已有其他版本可保留。
echo https://www.python.org/downloads/windows/
if not exist "%LOCALAPPDATA%\Microsoft\WindowsApps\winget.exe" goto failed
"%SystemRoot%\System32\choice.exe" /c YN /n /m "通过 WinGet 为当前用户安装 Python 3.13？ [Y] 安装  [N] 退出  "
if not "%errorlevel%"=="1" exit /b 2
"%LOCALAPPDATA%\Microsoft\WindowsApps\winget.exe" install --id Python.Python.3.13 --exact --source winget --scope user --architecture x64 --interactive
if not "%errorlevel%"=="0" goto failed
if not exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" goto failed
"%LOCALAPPDATA%\Programs\Python\Python313\python.exe" -I -X utf8 launch_source.py
goto result
:launcher
py -3.13 -I -X utf8 launch_source.py
goto result
:local
python -I -X utf8 launch_source.py
goto result
:runtime
".runtime\Scripts\python.exe" -I -X utf8 launch_source.py
:result
if errorlevel 2 exit /b 2
if not "%errorlevel%"=="0" goto failed
start "" ".runtime\Scripts\pythonw.exe" -E -s -X utf8 source_ui.py %MODE%
exit /b 0
:failed
echo 请确认 Python 3.13 x64 和运行库已安装，再重新双击启动。详见 SOURCE_RUN.md。
pause
exit /b 1
