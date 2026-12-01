"""会话自动标题：取用户第一句话，截断到 10 字以内。

刻意不调模型、不耗配额：标题只是让多个会话 Tab 能互相区分，
用首句熵已经足够；模型摘要会引入一次额外调用与等待。
"""
from __future__ import annotations

import re

DEFAULT_TITLE = "新会话"
MAX_LEN = 10
_SENTENCE_END = re.compile(r"[。！？!?；;，,\n]")
_TRIM = " ，,、.。~～-—…\"'“”‘’ \t"


def auto_title(text: str) -> str:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return DEFAULT_TITLE
    first = _SENTENCE_END.split(clean, maxsplit=1)[0].strip(_TRIM)
    if not first:
        first = clean.strip(_TRIM)
    if not first:
        return DEFAULT_TITLE
    return first[:MAX_LEN] + "…" if len(first) > MAX_LEN else first
