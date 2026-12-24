@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0" || goto fail
echo Stabschef Full - Windows installer
echo No model requests will be made during installation.
set "WHEEL=dist\stabschef_mcp-0.3.8-py3-none-any.whl"
set "ENV_PY=.venv\Scripts\python.exe"
if not exist "%WHEEL%" goto missing
call :finduv
if exist "%ENV_PY%" goto checkenv
if exist ".venv\NUL" goto brokenenv

rem Reuse uv-managed Python, without fetching a new interpreter.
if not defined UV_CMD goto trypy
"%UV_CMD%" venv --no-python-downloads --python ">=3.10,<3.15" .venv
if not errorlevel 1 if exist "%ENV_PY%" goto checkenv
if exist ".venv\NUL" goto brokenenv

:trypy
where py.exe >nul 2>nul
if errorlevel 1 goto trypython
py -3 -c "import sys; sys.exit(not ((3,10) <= sys.version_info[:2] < (3,15)))" >nul 2>nul
if errorlevel 1 goto trypython
py -3 -m venv .venv || goto fail
goto checkenv

:trypython
rem Skip Microsoft Store's placeholder executable.
for /f "delims=" %%P in ('where python.exe 2^>nul ^| findstr /I /V /L /C:"\Microsoft\WindowsApps"') do (
  "%%P" -c "import sys; sys.exit(not ((3,10) <= sys.version_info[:2] < (3,15)))" >nul 2>nul
  if not errorlevel 1 (
    "%%P" -m venv .venv || goto fail
    goto checkenv
  )
)
echo No usable Python 3.10-3.14 was found.
echo Install Python or make an existing uv-managed Python available, then retry.
goto fail

:checkenv
"%ENV_PY%" -c "import sys; sys.exit(not ((3,10) <= sys.version_info[:2] < (3,15) and sys.prefix != sys.base_prefix))" >nul 2>nul
if errorlevel 1 goto brokenenv

rem uv-created environments may have no pip. Use uv pip when available.
if not defined UV_CMD goto usepip
"%UV_CMD%" pip install --python "%ENV_PY%" --offline --no-index --find-links "dist/deps" "%WHEEL%"
if not errorlevel 1 goto register
echo Offline installation did not succeed. Network access may be required.
choice /C YN /N /M "Download missing dependencies? [Y/N] "
if errorlevel 2 goto fail
if errorlevel 1 (
  "%UV_CMD%" pip install --python "%ENV_PY%" "%WHEEL%" || goto fail
  goto register
)
goto fail

:usepip
"%ENV_PY%" -m pip --version >nul 2>nul
if errorlevel 1 (
  "%ENV_PY%" -m ensurepip || goto fail
)
"%ENV_PY%" -m pip install --no-index --find-links "dist/deps" "%WHEEL%"
if not errorlevel 1 goto register
echo Offline installation did not succeed. Network access may be required.
choice /C YN /N /M "Download missing dependencies? [Y/N] "
if errorlevel 2 goto fail
if errorlevel 1 (
  "%ENV_PY%" -m pip install "%WHEEL%" || goto fail
  goto register
)
goto fail

:register
"%ENV_PY%" -c "import yaml, stabschef.full_mcp" || goto fail
"%ENV_PY%" install_full.py || goto fail
pause
exit /b 0

:missing
echo Package files are missing. Fully extract the original ZIP first.
goto fail

:brokenenv
echo The existing .venv is incomplete or not compatible.
echo Close programs using it, rename .venv to a backup name, and run again.
echo The installer will not delete the existing environment.
goto fail

:fail
echo Installation did not complete. Keep the output for troubleshooting.
pause
exit /b 1

:finduv
set "UV_CMD="
if defined STABSCHEF_UV if exist "%STABSCHEF_UV%" (
  set "UV_CMD=%STABSCHEF_UV%"
  exit /b 0
)
where uv.exe >nul 2>nul
if not errorlevel 1 (
  set "UV_CMD=uv.exe"
  exit /b 0
)
for %%P in ("%USERPROFILE%\.local\bin\uv.exe" "%USERPROFILE%\.cargo\bin\uv.exe" "%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe") do (
  if exist "%%~P" (
    set "UV_CMD=%%~P"
    exit /b 0
  )
)
exit /b 0
