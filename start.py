# -*- coding: utf-8 -*-
"""启动入口：自动选端口、自动打开浏览器、打印手机访问地址。"""
import os
import socket
import sys
import threading
import webbrowser

BASE = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE)
sys.path.insert(0, BASE)


def fix_console_encoding():
    """按控制台代码页设置输出编码，避免 Python 3.15 默认 UTF-8 导致中文乱码。"""
    try:
        import ctypes
        cp = ctypes.windll.kernel32.GetConsoleOutputCP()
        enc = {65001: "utf-8", 936: "gbk", 950: "big5"}.get(cp)
        if enc:
            sys.stdout.reconfigure(encoding=enc, errors="replace")
            sys.stderr.reconfigure(encoding=enc, errors="replace")
    except Exception:
        pass


def pick_port(start=8000, end=8020):
    for port in range(start, end):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return 8000


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return None
    finally:
        s.close()


def check_deps():
    missing = []
    for mod in ("fastapi", "uvicorn", "multipart", "fitz"):
        try:
            __import__(mod)
        except Exception:
            missing.append(mod)
    return missing


def main():
    fix_console_encoding()

    missing = check_deps()
    if missing:
        print("[错误] 缺少依赖：%s" % ", ".join(missing))
        print("请先运行： python -m pip install -r requirements.txt")
        input("按回车退出…")
        return 2

    import uvicorn

    port = pick_port()
    local_url = "http://127.0.0.1:%d" % port
    ip = lan_ip()
    print("=" * 58)
    print("  金融投研系统 FinResearch 已启动")
    print("  电脑访问：%s" % local_url)
    if ip:
        print("  手机访问：http://%s:%d   （手机与电脑连同一 WiFi）" % (ip, port))
    print("  演示账号：researcher / demo1234")
    print("  关闭本窗口即停止服务")
    print("=" * 58)

    threading.Timer(1.5, lambda: webbrowser.open(local_url)).start()
    try:
        uvicorn.run("app.main:app", host="0.0.0.0", port=port, log_level="warning")
    except KeyboardInterrupt:
        print("\n已停止。")
    except Exception as e:
        print("[错误] 启动失败：%s" % e)
        input("按回车退出…")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
