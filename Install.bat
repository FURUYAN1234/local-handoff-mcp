@echo off
setlocal
if /i "%~1"=="--wsl" (
  call "%~dp0Install-WSL.bat" %2 %3 %4 %5 %6 %7 %8 %9
  exit /b
)
call "%~dp0Windows.bat" install %*
set "result=%errorlevel%"
if not "%result%"=="0" echo Installation stopped. See the message above.
if "%~1"=="" pause
exit /b %result%
