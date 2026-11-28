import os
import sys

# pyproject.toml ya declara pythonpath = ["src"] para pytest, pero dejamos
# este insert como respaldo (por ejemplo, si alguien corre un archivo de
# pruebas suelto con `python tests/test_x.py` en vez de con pytest).
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
