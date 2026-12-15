from __future__ import annotations

import asyncio
import json
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from ..config import get_settings
from ..db import get_db
from ..deps import get_current_user
from ..errors import ApiError
from ..llm.registry import get_adapter
from ..memory import memory_clause, record_fact
from ..pipeline.guard import scan as guard_scan
from ..pets import load_pet, pet_clause
from ..quota import check_quota, consume_quota, log_llm_call
from ..scenes import tone_clause, tone_of
from ..schemas import ConversationCreateIn, MessageCreateIn
from ..suggestions import generate_suggestions
from ..titles import DEFAULT_TITLE, auto_title
from .personas import ensure_active

router = APIRouter(tags=["chat"], dependencies=[Depends(get_current_user)])


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _owned_persona(conn: sqlite3.Connection, user_id: str, persona_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM personas WHERE id=? AND user_id=?", (persona_id, user_id)
    ).fetchone()
    if row is None:
        raise ApiError(404, "PERSONA_NOT_FOUND", "人格不存在")
    return row


def _owned_conversation(conn: sqlite3.Connection, user_id: str, cid: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM conversations WHERE id=? AND user_id=?", (cid, user_id)
    ).fetchone()
    if row is None:
        raise ApiError(404, "CONVERSATION_NOT_FOUND", "会话不存在")
    return row


def _message_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "role": row["role"],
        "content": row["content"],
        "tokens": row["tokens"],
        "created_at": row["created_at"],
    }


def _compose_system_prompt(conn: sqlite3.Connection, persona: sqlite3.Row, user: sqlite3.Row) -> str:
    """生成期 system_prompt + 长期记忆 + 宠物状态 + 运行时语气。只拼接，不重写人设。

    长期记忆按 persona 维度（跨会话），宠物与语气都在对话时现算：
    点开关 / 喂宠物 / 删记忆卡立刻生效，不重跑工程师模型、不耗生成配额。
    顺序：记忆放最前（背景事实），宠物其次，语气最后修饰整个表达。
    """
    spec = json.loads(persona["spec_json"])
    pieces = [spec["system_prompt"]]
    memory = memory_clause(conn, persona["id"])
    if memory:
        pieces.append(memory)
    pet = pet_clause(load_pet(conn, persona["id"]))
    if pet:
        pieces.append(pet)
    tone = tone_of(user)
    clause = tone_clause(tone)
    if any(tone.values()) and clause:
        pieces.append(clause)
    return "\n".join(pieces)


def _sse(event: str, data: Dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _chat_context(
    conn: sqlite3.Connection, conversation_id: str, persona: sqlite3.Row, user: sqlite3.Row
) -> List[Dict[str, str]]:
    """system_prompt + 最近 N 条历史。发送与重生成共用，避免两处窗口口径漂移。"""
    s = get_settings()
    history = conn.execute(
        "SELECT role, content FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT ?",
        (conversation_id, s.chat_history_window),
    ).fetchall()
    messages = [{"role": "system", "content": _compose_system_prompt(conn, persona, user)}]
    messages += [{"role": h["role"], "content": h["content"]} for h in reversed(history)]
    return messages


def _apply_auto_title(conn: sqlite3.Connection, conv: sqlite3.Row, content: str) -> Optional[str]:
    """首条用户消息落地时把「新会话」换成首句标题；已有标题一律不动。"""
    if conv["title"] != DEFAULT_TITLE:
        return None
    title = auto_title(content)
    if title == DEFAULT_TITLE:
        return None
    conn.execute("UPDATE conversations SET title=? WHERE id=?", (title, conv["id"]))
    return title


def _reply_events(
    *, conn, conversation_id, user, persona, adapter, messages,
    meta_extra: Dict[str, Any], last_user: str, on_error=None,
):
    """SSE 序列 meta → token* → done → suggestions，发送与重生成共用。

    差异只在 meta 内容与失败回滚语义（on_error）。tone_of 必须在生成器内部现取：
    早期版本在生成器里引用外层局部变量，抽函数后变量删除导致首帧 NameError，
    前端永久卡在加载态。
    """
    started = time.monotonic()

    async def event_gen():
        yield _sse("meta", {**meta_extra, "tone": tone_of(user)})
        # 危机兜底：只扫用户输入（流式输出中间态易误判，不扫），命中即推资源卡。
        # 复用生成期同一套 guard.scan（含否定语境豁免），生命安全不赌模型这次是否吐对字。
        # 放在 token 之前，卡片随回复一起出现；失败回滚也不影响这条资源信息。
        try:
            report = guard_scan(last_user)
            if "crisis_expression" in report.flags:
                yield _sse("safety_card", {
                    "resources": report.resources,
                    "summary": report.summary,
                })
        except Exception:  # noqa: BLE001 - 护栏兜底出问题绝不能打断对话
            pass
        chunks: List[str] = []
        try:
            async for delta in adapter.chat_stream(messages):
                if not delta:
                    continue
                chunks.append(delta)
                yield _sse("token", {"text": delta})
        except Exception as e:  # noqa: BLE001 - 上游错误以 error 事件送达
            log_llm_call(conn, user["id"], "persona", adapter.name, adapter.cfg.model, int((time.monotonic() - started) * 1000), "error", str(e))
            if on_error:
                on_error()
            conn.commit()
            yield _sse("error", {"message": f"人格 AI 调用失败: {e}"})
            return

        except asyncio.CancelledError:
            log_llm_call(
                conn, user["id"], "persona", adapter.name, adapter.cfg.model,
                int((time.monotonic() - started) * 1000), "cancelled",
            )
            if on_error:
                on_error()
            conn.commit()
            raise

        reply = "".join(chunks).strip() or "……"
        log_llm_call(conn, user["id"], "persona", adapter.name, adapter.cfg.model, int((time.monotonic() - started) * 1000), "ok", "")
        tokens = max(1, len(reply) // 2)
        now2 = _utcnow()
        try:
            consume_quota(conn, user["id"], "chat")
        except ApiError as e:
            if on_error:
                on_error()
            conn.commit()
            yield _sse("error", {"message": e.message})
            return
        cur2 = conn.execute(
            "INSERT INTO messages (conversation_id, role, content, tokens, created_at) VALUES (?,?,?,?,?)",
            (conversation_id, "assistant", reply, tokens, now2),
        )
        conn.execute("UPDATE conversations SET updated_at=? WHERE id=?", (now2, conversation_id))
        fresh = conn.execute("SELECT quota_chat_used, quota_chat_daily FROM users WHERE id=?", (user["id"],)).fetchone()
        conn.commit()
        yield _sse("done", {
            "assistant_message": {"id": cur2.lastrowid, "role": "assistant", "content": reply, "tokens": tokens, "created_at": now2},
            "quota": {"chat_used": fresh["quota_chat_used"], "chat_daily": fresh["quota_chat_daily"]},
        })

        # 追问建议：done 之后再发，主回复不被拖慢；不耗用户对话配额。
        try:
            spec = json.loads(persona["spec_json"])
            questions = await generate_suggestions(
                adapter,
                name=spec.get("name") or "伙伴",
                last_user=last_user,
                reply=reply,
                scene=persona["scene_id"] or "",
            )
            log_llm_call(conn, user["id"], "suggest", adapter.name, adapter.cfg.model, 0, "ok", "")
            conn.commit()
            yield _sse("suggestions", {"questions": questions})
        except Exception:  # noqa: BLE001 - 追问失败不该影响已完成的回复
            pass

    return event_gen()


def _streaming_response(event_gen) -> StreamingResponse:
    return StreamingResponse(
        event_gen,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/personas/{persona_id}/conversations")
def list_conversations(
    persona_id: str,
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> Dict[str, Any]:
    _owned_persona(conn, user["id"], persona_id)
    rows = conn.execute(
        "SELECT * FROM conversations WHERE user_id=? AND persona_id=? ORDER BY updated_at DESC",
        (user["id"], persona_id),
    ).fetchall()
    return {
        "items": [
            {
                "id": r["id"],
                "title": r["title"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]
    }


@router.post("/personas/{persona_id}/conversations", status_code=201)
def create_conversation(
    persona_id: str,
    body: ConversationCreateIn,
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> Dict[str, Any]:
    persona = _owned_persona(conn, user["id"], persona_id)
    ensure_active(persona)
    cid, now = str(uuid.uuid4()), _utcnow()
    title = (body.title or "").strip() or "新会话"
    conn.execute(
        "INSERT INTO conversations (id, persona_id, user_id, title, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?)",
        (cid, persona_id, user["id"], title, now, now),
    )
    # 种子开场白：与建造揭晓中打出的内容一致
    spec = json.loads(persona["spec_json"])
    conn.execute(
        "INSERT INTO messages (conversation_id, role, content, tokens, created_at) VALUES (?,?,?,?,?)",
        (cid, "assistant", spec["opening_message"], 0, now),
    )
    return {"id": cid, "title": title, "created_at": now, "updated_at": now}


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(
    conversation_id: str,
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> None:
    """关闭会话：只删自己的，消息随会话一起清掉；人格与主页面不受影响。"""
    _owned_conversation(conn, user["id"], conversation_id)
    conn.execute("DELETE FROM messages WHERE conversation_id=?", (conversation_id,))
    conn.execute("DELETE FROM conversations WHERE id=?", (conversation_id,))


@router.get("/conversations/{conversation_id}/messages")
def get_messages(
    conversation_id: str,
    before_id: Optional[int] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> Dict[str, Any]:
    _owned_conversation(conn, user["id"], conversation_id)
    if before_id is not None:
        rows = conn.execute(
            "SELECT * FROM messages WHERE conversation_id=? AND id<? ORDER BY id DESC LIMIT ?",
            (conversation_id, before_id, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT ?",
            (conversation_id, limit),
        ).fetchall()
    return {"items": [_message_dict(r) for r in reversed(rows)]}


@router.post("/conversations/{conversation_id}/messages/stream")
async def send_message_stream(
    conversation_id: str,
    body: MessageCreateIn,
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> StreamingResponse:
    """M1：SSE 流式。事件序列 meta → token* → done；失败时 error（并回滚用户消息，与 M0 语义一致）。"""
    conv = _owned_conversation(conn, user["id"], conversation_id)
    persona = _owned_persona(conn, user["id"], conv["persona_id"])
    ensure_active(persona)
    check_quota(conn, user, "chat")

    now = _utcnow()
    cur = conn.execute(
        "INSERT INTO messages (conversation_id, role, content, tokens, created_at) VALUES (?,?,?,?,?)",
        (conversation_id, "user", body.content, 0, now),
    )
    user_msg = {"id": cur.lastrowid, "role": "user", "content": body.content, "tokens": 0, "created_at": now}
    title = _apply_auto_title(conn, conv, body.content)
    record_fact(conn, persona["id"], body.content)  # 长期记忆：关键背景跨会话记住，不耗配额
    messages = _chat_context(conn, conversation_id, persona, user)
    adapter = get_adapter("persona")
    # Release SQLite's writer lock before waiting on the upstream model.
    conn.commit()

    def rollback() -> None:
        # 失败时用户消息不该留在库里；首句标题随消息一起撤销，等下次成功再定。
        conn.execute("DELETE FROM messages WHERE id=?", (user_msg["id"],))
        if title:
            conn.execute("UPDATE conversations SET title=? WHERE id=?", (DEFAULT_TITLE, conv["id"]))

    return _streaming_response(_reply_events(
        conn=conn,
        conversation_id=conversation_id,
        user=user,
        persona=persona,
        adapter=adapter,
        messages=messages,
        meta_extra={"user_message": user_msg, "title": title},
        last_user=body.content,
        on_error=rollback,
    ))


@router.post("/conversations/{conversation_id}/messages")
async def send_message(
    conversation_id: str,
    body: MessageCreateIn,
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> Dict[str, Any]:
    """M0：非流式，整条返回。M1 升级点：改 SSE（chat_stream 逐 token 推送）。"""
    conv = _owned_conversation(conn, user["id"], conversation_id)
    persona = _owned_persona(conn, user["id"], conv["persona_id"])
    ensure_active(persona)
    check_quota(conn, user, "chat")

    now = _utcnow()
    cur = conn.execute(
        "INSERT INTO messages (conversation_id, role, content, tokens, created_at) VALUES (?,?,?,?,?)",
        (conversation_id, "user", body.content, 0, now),
    )
    user_msg = {"id": cur.lastrowid, "role": "user", "content": body.content, "tokens": 0, "created_at": now}
    title = _apply_auto_title(conn, conv, body.content)
    record_fact(conn, persona["id"], body.content)  # 长期记忆：关键背景跨会话记住，不耗配额

    # 上下文：system_prompt + 最近 N 条历史（含刚插入的用户消息）
    messages = _chat_context(conn, conversation_id, persona, user)

    adapter = get_adapter("persona")
    # Persist the user turn, then let other requests write while the model responds.
    conn.commit()
    started = time.monotonic()
    try:
        reply = await adapter.chat_text(messages)
        status, err = "ok", ""
    except asyncio.CancelledError:
        conn.execute("DELETE FROM messages WHERE id=?", (user_msg["id"],))
        if title:
            conn.execute("UPDATE conversations SET title=? WHERE id=?", (DEFAULT_TITLE, conv["id"]))
        conn.commit()
        raise
    except Exception as e:  # noqa: BLE001 - 上游错误统一转 502
        conn.execute("DELETE FROM messages WHERE id=?", (user_msg["id"],))
        if title:
            conn.execute("UPDATE conversations SET title=? WHERE id=?", (DEFAULT_TITLE, conv["id"]))
        conn.commit()
        raise ApiError(502, "LLM_UPSTREAM_ERROR", f"人格 AI 调用失败: {e}")
    latency = int((time.monotonic() - started) * 1000)
    log_llm_call(conn, user["id"], "persona", adapter.name, adapter.cfg.model, latency, status, err)

    tokens = max(1, len(reply) // 2)
    now2 = _utcnow()
    try:
        consume_quota(conn, user["id"], "chat")
    except ApiError:
        conn.rollback()
        conn.execute("DELETE FROM messages WHERE id=?", (user_msg["id"],))
        if title:
            conn.execute("UPDATE conversations SET title=? WHERE id=?", (DEFAULT_TITLE, conv["id"]))
        conn.commit()
        raise
    cur2 = conn.execute(
        "INSERT INTO messages (conversation_id, role, content, tokens, created_at) VALUES (?,?,?,?,?)",
        (conversation_id, "assistant", reply, tokens, now2),
    )
    conn.execute("UPDATE conversations SET updated_at=? WHERE id=?", (now2, conversation_id))
    return {
        "user_message": user_msg,
        "title": title,
        "assistant_message": {
            "id": cur2.lastrowid,
            "role": "assistant",
            "content": reply,
            "tokens": tokens,
            "created_at": now2,
        },
    }


@router.post("/conversations/{conversation_id}/messages/regenerate")
async def regenerate_message(
    conversation_id: str,
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> StreamingResponse:
    """重新生成最后一条助手回复。

    删除旧回复后用剩余历史重跑，因此模型看不到自己刚才说过的话；
    不新增用户消息、不改会话标题。上游失败时把旧回复按原 id 插回，
    避免「点一下重生成，失败后连原回复也没了」。
    """
    conv = _owned_conversation(conn, user["id"], conversation_id)
    persona = _owned_persona(conn, user["id"], conv["persona_id"])
    ensure_active(persona)
    check_quota(conn, user, "chat")

    last = conn.execute(
        "SELECT * FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT 1",
        (conversation_id,),
    ).fetchone()
    has_user = conn.execute(
        "SELECT 1 FROM messages WHERE conversation_id=? AND role='user' LIMIT 1",
        (conversation_id,),
    ).fetchone()
    if last is None or last["role"] != "assistant" or has_user is None:
        raise ApiError(409, "NO_REPLY_TO_REGENERATE", "当前没有可重新生成的回复")

    conn.execute("DELETE FROM messages WHERE id=?", (last["id"],))
    messages = _chat_context(conn, conversation_id, persona, user)
    last_user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
    adapter = get_adapter("persona")
    # The old reply is retained in memory and restored on failure; don't hold a write lock
    # while waiting for the replacement from the model.
    conn.commit()

    def restore() -> None:
        conn.execute(
            "INSERT INTO messages (id, conversation_id, role, content, tokens, created_at) VALUES (?,?,?,?,?,?)",
            (last["id"], conversation_id, last["role"], last["content"], last["tokens"], last["created_at"]),
        )

    return _streaming_response(_reply_events(
        conn=conn,
        conversation_id=conversation_id,
        user=user,
        persona=persona,
        adapter=adapter,
        messages=messages,
        meta_extra={"regenerate": True, "replaced_message_id": last["id"]},
        last_user=last_user,
        on_error=restore,
    ))
