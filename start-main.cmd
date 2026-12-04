@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
set "MAIN_DIR="
set "BASE="
set "CURRENT="
set "ACTIVE="
set "PUSHED="
set "HERE=%~dp0"
for /f "delims=" %%D in ('git -C "%HERE%." for-each-ref --format^="%%(worktreepath)" refs/heads/main') do set "MAIN_DIR=%%D"
if not defined MAIN_DIR goto :missing
pushd "%MAIN_DIR%" || goto :missing
set "PUSHED=1"
for /f %%S in ('git rev-parse HEAD') do set "CURRENT=%%S"
for /f %%S in ('git rev-parse refs/remotes/origin/main') do set "BASE=%%S"
if not defined BASE goto :missing
if not "%BASE%"=="%CURRENT%" goto :stale
for /f %%S in ('git branch --show-current') do set "ACTIVE=%%S"
if not "%ACTIVE%"=="main" goto :missing
for /f "delims=" %%S in ('git status --porcelain --untracked-files^=normal -- src data release migrations') do goto :dirty
set "PY=%MAIN_DIR%\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%HERE%.venv\Scripts\python.exe"
if not exist "%PY%" for /f "delims=" %%D in ('git rev-parse --path-format^=absolute --git-common-dir') do set "PY=%%D\..\.venv\Scripts\python.exe"
if not exist "%PY%" goto :nopy
echo UEBench main %CURRENT%
echo "%CD%"
if /i "%~1"=="--check" (
    "%PY%" -I -X utf8 -c "import sys; from pathlib import Path; sys.path.insert(0, str(Path('src').resolve())); import uebench.main as app; print(app.__file__); assert Path(app.__file__).resolve() == Path('src/uebench/main.py').resolve()"
    goto :done
)
"%PY%" -I -X utf8 -c "import sys; from pathlib import Path; sys.path.insert(0,str(Path('src').resolve())); from uebench.main import main; raise SystemExit(main())"
:done
set "RC=%errorlevel%"
popd
exit /b %RC%

:stale
echo Local main differs from origin/main. Update the main worktree before launching:
echo "%MAIN_DIR%"
goto :fail
:missing
echo Cannot locate a main worktree matching the locally fetched origin/main.
goto :fail
:nopy
echo Install requirements.lock in the main or repository .venv before launching.
:fail
if /i not "%~1"=="--check" pause
if defined PUSHED popd
exit /b 1

:dirty
echo Local main has runtime file changes. Check the main worktree before launching.
goto :fail
