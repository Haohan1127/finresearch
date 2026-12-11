# -*- coding: utf-8 -*-
"""业务异常：统一转成 {code, message, data, trace_id} 包裹。"""


class ApiError(Exception):
    def __init__(self, code: int, message: str):
        self.code = code
        self.message = message
        super().__init__(message)
