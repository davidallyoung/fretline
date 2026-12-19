@echo off
rem Keep the CUDA or CPU build selected by uv sync.
uv run --directory "%~dp0." --no-sync python -m fretline
if errorlevel 1 pause
