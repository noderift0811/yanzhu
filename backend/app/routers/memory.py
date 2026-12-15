"""长期记忆接口：查看 / 删除「ta 记住的事」。确定性读写，不调 LLM、不耗配额。

- GET    /personas/{id}/memories        列出事实卡
- DELETE /personas/{id}/memories/{fid}  删除一张（删后立即从 system_prompt 消失）
"""
from __future__ import annotations

import sqlite3
from typing import Any, Dict, List

from fastapi import APIRouter, Depends

from ..db import get_db
from ..deps import get_current_user
from ..errors import ApiError
from ..memory import delete_fact, list_facts
from .personas import _owned

router = APIRouter(tags=["memory"], dependencies=[Depends(get_current_user)])


@router.get("/personas/{persona_id}/memories")
def get_memories(
    persona_id: str,
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> Dict[str, Any]:
    _owned(conn, persona_id, user["id"])
    items = list_facts(conn, persona_id)
    return {"items": items, "count": len(items)}


@router.delete("/personas/{persona_id}/memories/{fact_id}", status_code=204)
def remove_memory(
    persona_id: str,
    fact_id: int,
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> None:
    _owned(conn, persona_id, user["id"])
    if not delete_fact(conn, persona_id, fact_id):
        raise ApiError(404, "MEMORY_NOT_FOUND", "这条记忆不存在")
