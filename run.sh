#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  echo "[1/3] 创建虚拟环境 .venv ..."
  python3 -m venv .venv
fi

source .venv/bin/activate

echo "[2/3] 安装依赖 ..."
python -m pip install -q --disable-pip-version-check -r requirements.txt

echo "[3/3] 启动服务：http://127.0.0.1:8000"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
