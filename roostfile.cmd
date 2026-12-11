@echo off
rem Roostfile for AI agents. Prints one JSON reply; see roostfile_cli.py or run: roostfile --help
setlocal
for /f "tokens=2 delims=:." %%c in ('chcp') do set "ROOSTFILE_CP=%%c"
chcp 65001 >nul 2>&1
set "ROOSTFILE_PY=%~dp0runtime\python.exe"
if not exist "%ROOSTFILE_PY%" set "ROOSTFILE_PY=python"
"%ROOSTFILE_PY%" "%~dp0roostfile_cli.py" %*
set "ROOSTFILE_RC=%ERRORLEVEL%"
if defined ROOSTFILE_CP chcp %ROOSTFILE_CP% >nul 2>&1
exit /b %ROOSTFILE_RC%
