"""
conftest.py – wird von pytest vor allen Testdateien geladen.

config.py liest die Umgebungsvariablen beim ersten Import. Damit es egal ist,
welche Testdatei config.py zuerst importiert, werden die Test-Werte hier gesetzt.
"""
import os

os.environ.setdefault('SECRET_KEY', 'test-secret-key-0123456789abcdef0123456789abcdef')
os.environ.setdefault('MAX_CONTENT_LENGTH', '300000')
