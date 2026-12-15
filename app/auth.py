# -*- coding: utf-8 -*-
"""极简 JWT（HMAC-SHA256）实现：不引入 PyJWT，够课程项目用。"""
import base64
import hashlib
import hmac
import json
import time

from fastapi import Header

from .config import SECRET, TOKEN_TTL
from .errors import ApiError


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("utf-8").rstrip("=")


def _unb64(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def create_token(user_id: str, ttl: int = None) -> str:
    payload = json.dumps({"uid": user_id, "exp": int(time.time()) + (ttl or TOKEN_TTL)}, separators=(",", ":"))
    body = _b64(payload.encode("utf-8"))
    sig = hmac.new(SECRET.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()
    return body + "." + sig


def decode_token(token: str) -> dict:
    try:
        body, sig = token.split(".", 1)
    except ValueError:
        raise ApiError(2001, "未登录或登录已过期")
    expect = hmac.new(SECRET.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expect):
        raise ApiError(2001, "未登录或登录已过期")
    try:
        payload = json.loads(_unb64(body))
    except Exception:
        raise ApiError(2001, "未登录或登录已过期")
    if int(payload.get("exp", 0)) < int(time.time()):
        raise ApiError(2001, "登录已过期，请重新登录")
    return payload


def current_user(authorization: str = Header(default=None, alias="Authorization")) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise ApiError(2001, "未登录或登录已过期")
    payload = decode_token(authorization.split(" ", 1)[1].strip())
    return payload["uid"]
