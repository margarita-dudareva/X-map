@echo off
rem Запуск приложения на Windows через Python из OSGeo4W.
set OSGEO4W_ROOT=C:\OSGeo4W
call "%OSGEO4W_ROOT%\bin\o4w_env.bat"
set QGIS_PREFIX_PATH=%OSGEO4W_ROOT%\apps\qgis-ltr
set PYTHONPATH=%OSGEO4W_ROOT%\apps\qgis-ltr\python;%OSGEO4W_ROOT%\apps\qgis-ltr\python\plugins;%PYTHONPATH%
python "%~dp0app\main.py" %*
