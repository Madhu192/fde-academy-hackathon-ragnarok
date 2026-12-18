"""Vercel entry point: serves the FastAPI app in app/app.py as one Python function."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.app import app  # noqa: E402,F401
