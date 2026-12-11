@echo off
chcp 936 >nul
setlocal
cd /d "%~dp0"
title 金融投研系统 FinResearch

echo.
echo ============================================
echo   金融投研系统 FinResearch 启动中
echo ============================================
echo.

set "PY=python"
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"

if exist ".venv\Scripts\python.exe" goto venv_ok
echo [1/3] 首次运行，正在创建运行环境，请稍候...
%PY% -m venv .venv
if errorlevel 1 goto err_python
goto deps

:venv_ok
echo [1/3] 运行环境已存在

:deps
call ".venv\Scripts\activate.bat"
echo [2/3] 检查依赖...
python -c "import fastapi, uvicorn, multipart, fitz" >nul 2>nul
if not errorlevel 1 goto start
echo       正在安装依赖，首次约 1 分钟...
python -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 python -m pip install -q --disable-pip-version-check -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
if errorlevel 1 goto err_pip

:start
echo [3/3] 启动服务...
echo.
python start.py
echo.
echo 服务已停止。若浏览器未自动打开，请手动访问上方显示的地址。
pause
exit /b 0

:err_python
echo.
echo [错误] 没有找到可用的 Python。
echo 请安装 Python 3.10 以上版本，安装时勾选 Add Python to PATH。
pause
exit /b 1

:err_pip
echo.
echo [错误] 依赖安装失败，请检查网络后重试。
pause
exit /b 1
