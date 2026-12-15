from __future__ import annotations

import sqlite3
from typing import Any, Dict, List

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..db import get_db
from ..deps import get_current_user
from ..private_corpus import MAX_CHARS, MAX_DOCS, add, list_docs, remove, retrieve as retrieve_merged

router = APIRouter(prefix="/corpus", tags=["corpus"], dependencies=[Depends(get_current_user)])


class CorpusIn(BaseModel):
    title: str = Field(default="我的语料", min_length=1, max_length=40)
    content: str = Field(min_length=1, max_length=MAX_CHARS)


@router.get("")
def docs(
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> Dict[str, Any]:
    return {"items": list_docs(conn, user["id"]), "max": MAX_DOCS, "max_chars": MAX_CHARS}


@router.post("", status_code=201)
def add_doc(
    body: CorpusIn,
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> Dict[str, Any]:
    return add(conn, user["id"], body.title, body.content)


@router.delete("/{doc_id}")
def delete_doc(
    doc_id: str,
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> Dict[str, Any]:
    return {"deleted": remove(conn, user["id"], doc_id)}


@router.get("/search")
def search(
    q: str,
    top_k: int = 3,
    preset_id: str | None = None,
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> Dict[str, Any]:
    """现场验证：私有语料命中、且内置护栏条目仍占位。"""
    from ..private_corpus import entries_of

    hits = retrieve_merged(q, top_k=min(max(top_k, 1), 8), preset_id=preset_id, private_entries=entries_of(conn, user["id"]))
    return {"query": q, "count": len(hits), "hits": hits}
