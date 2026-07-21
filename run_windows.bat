@echo off
rem Запуск приложения на Windows — чистый Python (Tkinter), QGIS не нужен.
rem Использует app\.venv, если он создан (нужны tkinter + opencv-python + numpy —
rem см. components/README.md, раздел "Запуск приложения"), иначе - python из PATH.

set DIR=%~dp0

if exist "%DIR%app\.venv\Scripts\python.exe" (
    "%DIR%app\.venv\Scripts\python.exe" "%DIR%app\main.py" %*
) else (
    python "%DIR%app\main.py" %*
)
