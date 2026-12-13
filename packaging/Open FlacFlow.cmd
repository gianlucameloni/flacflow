@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
if not exist "%~dp0runtime\python.exe" set "PATH=%PATH%;%USERPROFILE%\.local\bin;%SystemDrive%\msys64\ucrt64\bin"
setlocal EnableDelayedExpansion
:menu
echo.
echo FlacFlow
echo Enter = open your library    D = try the demo    Q = quit
set "selection="
set /p "selection=> "
if /i "!selection!"=="Q" goto quit
if /i "!selection!"=="D" goto demo
if defined selection goto menu
endlocal
set "mode="
goto start
:demo
endlocal
set "mode=--demo --port 0"
:start
if exist "%~dp0runtime\python.exe" goto launch
where uv.exe >nul 2>nul
if errorlevel 1 goto missing
:launch
call flacflow.cmd %mode% %*
set "status=%errorlevel%"
if "%status%"=="0" goto done
if "%status%"=="130" goto done
if "%status%"=="-1073741510" goto done
goto failure
:missing
echo FlacFlow could not find uv. Install uv and reopen this launcher.
set "status=1"
:failure
echo.
echo See README.md in the extracted FlacFlow folder for setup instructions.
pause
:done
popd
exit /b %status%
:quit
endlocal
popd
exit /b 0
