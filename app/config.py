# -*- coding: utf-8 -*-
"""全局配置。"""
import os
import pathlib

BASE_DIR = pathlib.Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
BRIEF_DIR = DATA_DIR / "briefs"
DB_PATH = DATA_DIR / "finresearch.db"

for d in (DATA_DIR, UPLOAD_DIR, BRIEF_DIR):
    d.mkdir(parents=True, exist_ok=True)

SECRET = os.getenv("FR_SECRET", "finresearch-dev-secret")
TOKEN_TTL = 8 * 3600
REMEMBER_TTL = 30 * 24 * 3600

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()
DEEPSEEK_URL = os.getenv("DEEPSEEK_URL", "https://api.deepseek.com/chat/completions")
MODEL_NAME = os.getenv("FR_MODEL", "deepseek-chat")

DEMO_USER = "researcher"
DEMO_PASSWORD = "demo1234"
