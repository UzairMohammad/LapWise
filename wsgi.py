"""WSGI entry point for PythonAnywhere (and other WSGI hosts).

On PythonAnywhere, point the web app's WSGI configuration file at this
project and make sure it imports `application` from here, e.g.:

    import sys
    sys.path.insert(0, "/home/<username>/LapWise")
    from wsgi import application
"""

import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(BASE_DIR, "app")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from app import app as application  # noqa: E402,F401
