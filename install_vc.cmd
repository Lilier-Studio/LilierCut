@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
set "CHECKONLY="
if /i "%~1"=="--check" set "CHECKONLY=1"
set "SYS=%SystemRoot%\System32"
if exist "%SystemRoot%\Sysnative\cmd.exe" set "SYS=%SystemRoot%\Sysnative"
set "DOWNLOAD=https://aka.ms/vc14/vc_redist.x64.exe"
set "WINGET=%LOCALAPPDATA%\Microsoft\WindowsApps\winget.exe"
echo Lilier Cut   /   Microsoft Visual C++ v14   /   Windows x64
if /i "%PROCESSOR_ARCHITECTURE%"=="AMD64" goto inspect
if /i "%PROCESSOR_ARCHITEW6432%"=="AMD64" goto inspect
echo 本包适用于 Windows 10 或 11 的 x64 电脑。未执行安装。
if not defined CHECKONLY pause
exit /b 3

:inspect
call :probe
set "RESULT=%errorlevel%"
if defined CHECKONLY exit /b %RESULT%
if "%RESULT%"=="0" goto ready
echo.
echo 只安装或更新微软运行库。请在安装窗口核对发布者与条款。
if not exist "%WINGET%" goto manual
"%SYS%\choice.exe" /c YN /n /m "通过 WinGet 安装或更新？ [Y] 继续  [N] 取消  "
if not "%errorlevel%"=="1" exit /b 2
"%WINGET%" install --id Microsoft.VCRedist.2015+.x64 --exact --source winget --interactive
if not "%errorlevel%"=="0" goto manual
call :probe
if errorlevel 1 goto manual
echo 如安装程序要求重启，请先重启电脑。
goto ready

:manual
echo 未确认安装成功。可从微软官网下载 x64 安装包，按提示安装后重新检查。
echo %DOWNLOAD%
echo https://learn.microsoft.com/zh-cn/cpp/windows/latest-supported-vc-redist/
"%SYS%\choice.exe" /c YN /n /m "用浏览器打开微软官方下载链接？ [Y] 打开  [N] 退出  "
if not "%errorlevel%"=="1" exit /b 2
start "" "%DOWNLOAD%"
exit /b 1

:ready
echo 可直接打开 LilierCut.exe。
pause
exit /b 0

:probe
for %%F in (msvcp140.dll msvcp140_1.dll msvcp140_2.dll vcruntime140.dll vcruntime140_1.dll) do if not exist "%SYS%\%%F" (
    echo 缺少 x64 运行库文件 %%F
    exit /b 1
)
"%SYS%\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; foreach ($dll in 'msvcp140','msvcp140_1','msvcp140_2','vcruntime140','vcruntime140_1') { $v=[Diagnostics.FileVersionInfo]::GetVersionInfo([IO.Path]::Combine([Environment]::SystemDirectory,$dll+'.dll')); if ($v.FileMajorPart -lt 14 -or ($v.FileMajorPart -eq 14 -and $v.FileMinorPart -lt 51)) { exit 1 } }; exit 0"
if not "%errorlevel%"=="0" (
    echo 版本低于本包建议的 14.51 或无法确认版本，建议更新。
    exit /b 1
)
echo 已检测到兼容版本的 x64 运行库文件，无需重复安装。
exit /b 0
