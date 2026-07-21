"""Точка входа приложения.

Вся логика — в ui/tk_app.py (Tkinter, чистый Python 3.12, без qgis/PyQt).
Этот файл — тонкая обёртка, оставленная точкой входа для совместимости с
run_macos.sh/run_windows.bat и с тем, как приложение запускали раньше.
"""
from ui.tk_app import main

if __name__ == "__main__":
    main()
