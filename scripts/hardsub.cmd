@echo off
rem hardsub —— Windows 包装脚本
rem 用法: hardsub.cmd <command> [options]
setlocal

if "%HARDSUB_WORKDIR%"=="" set "HARDSUB_WORKDIR=C:\hardsub"

set "PY=%HARDSUB_WORKDIR%\venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

"%PY%" "%~dp0hardsub.py" %*
