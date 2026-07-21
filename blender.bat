@echo off
if defined BLENDER_EXECUTABLE goto run
for /f "delims=" %%I in ('where blender.exe 2^>nul') do if not defined BLENDER_EXECUTABLE set "BLENDER_EXECUTABLE=%%I"
if not defined BLENDER_EXECUTABLE (
  echo Blender was not found. Set BLENDER_EXECUTABLE or add blender.exe to PATH. 1>&2
  exit /b 1
)
:run
"%BLENDER_EXECUTABLE%" %*
