@echo off
setlocal
if exist "%LOCALAPPDATA%\LocalHandoffMCP\current.json" (
  call "%~dp0Windows.bat" autosave
  exit /b
)
"%SystemRoot%\System32\wsl.exe" -d Ubuntu --exec /usr/bin/python3 -B -c "from pathlib import Path; import runpy,sys; entry=Path.home()/'.local/share/local-handoff-mcp/launch.py'; sys.argv=[str(entry),'autosave']; runpy.run_path(str(entry),run_name='__main__')"
exit /b %errorlevel%
