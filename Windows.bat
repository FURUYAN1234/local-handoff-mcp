@echo off
setlocal
set "mode=%~1"
if /i not "%mode%"=="install" if /i not "%mode%"=="dashboard" if /i not "%mode%"=="autosave" exit /b 2
set "root=%LOCALAPPDATA%\LocalHandoffMCP"
set "LOCAL_HANDOFF_RUNTIME=%root%\runtimes\python-3.14.11-amd64"
set "python=%LOCAL_HANDOFF_RUNTIME%\python.exe"
set "bootstrap=import os,runpy,sys;sys.argv=sys.argv[1:];sys.path.insert(0,os.path.dirname(os.path.abspath(sys.argv[0])));runpy.run_path(sys.argv[0],run_name='__main__')"
if /i not "%mode%"=="install" goto launch
if not exist "%python%" goto architecture
"%python%" -B -c "import sqlite3,ssl,tomllib"
if not errorlevel 1 goto install
:architecture
if /i "%PROCESSOR_ARCHITECTURE%"=="AMD64" goto provision
if /i "%PROCESSOR_ARCHITEW6432%"=="AMD64" goto provision
echo The Windows package requires Windows x64.
exit /b 1
:provision
echo Preparing the private Python 3.14.11 runtime from python.org...
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; $root=$env:LOCAL_HANDOFF_RUNTIME; $base=Split-Path -Parent $root; [IO.Directory]::CreateDirectory($base)>$null; $guard=[IO.File]::Open((Join-Path $base 'provision.lock'),'OpenOrCreate','ReadWrite','None'); try { $exe=Join-Path $root 'python.exe'; if([IO.File]::Exists($exe)){& $exe -B -c 'import sqlite3,ssl,tomllib'; if($LASTEXITCODE -eq 0){exit 0}}; $scratch=Join-Path $base ([Guid]::NewGuid().ToString('N')); [IO.Directory]::CreateDirectory($scratch)>$null; try { $zip=Join-Path $scratch 'python.zip'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -TimeoutSec 120 -MaximumRedirection 0 -Uri 'https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip' -OutFile $zip; $digest=[Security.Cryptography.SHA256]::Create(); $file=[IO.File]::OpenRead($zip); try {$hash=[BitConverter]::ToString($digest.ComputeHash($file))} finally {$file.Dispose();$digest.Dispose()}; if(($hash -replace '-','') -ne '52B9775FE08EB7344068FB2EA161482CD78FDCCBBE921603271CD60AAAEC5964'){throw 'Python ZIP checksum mismatch.'}; $stage=Join-Path $scratch 'candidate'; Add-Type -AssemblyName System.IO.Compression.FileSystem; [IO.Compression.ZipFile]::ExtractToDirectory($zip,$stage); & (Join-Path $stage 'python.exe') -B -c 'import sqlite3,ssl,tomllib'; if($LASTEXITCODE){throw 'Python failed validation.'}; $old=$null; if([IO.Directory]::Exists($root)){$old=$root+'.previous-'+[Guid]::NewGuid().ToString('N');[IO.Directory]::Move($root,$old)}; try {[IO.Directory]::Move($stage,$root)} catch {if($old){[IO.Directory]::Move($old,$root)};throw} } finally { if(Test-Path -LiteralPath $scratch){[IO.Directory]::Delete($scratch,$true)} } } finally {$guard.Dispose()}"
if errorlevel 1 exit /b 1
:install
"%python%" -B -c "%bootstrap%" "%~dp0install.py" --windows-home "%USERPROFILE%" %2 %3 %4 %5 %6 %7 %8 %9
exit /b %errorlevel%
:launch
if not exist "%python%" (
  echo The private Python runtime is missing. Run Install.bat again.
  exit /b 1
)
if /i "%mode%"=="dashboard" (
  if /i "%~2"=="--no-open" (
    "%python%" -B -c "%bootstrap%" "%root%\launch.py" dashboard
  ) else (
    "%python%" -B -c "%bootstrap%" "%root%\launch.py" --open dashboard
  )
  exit /b
)
"%python%" -B -c "%bootstrap%" "%root%\launch.py" autosave
exit /b %errorlevel%
