"""代码生成的版本化接口：生成 → 校验 → sandbox 预览 → 采用 / 回滚。

与 /agent/build 并行：五步链路照旧产 spec + 骨架，本接口在已有 active 人格上
再编译一份受限页面补丁。采用前补丁只存 code_versions(draft)，不进 principal
展示路径；采用才把 patch 写回 spec_json.code_patch，并把同人格旧 adopted 转 archived。
"""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict

from fastapi import APIRouter, Depends

from ..db import get_db
from ..deps import get_current_user
from ..errors import ApiError
from ..llm.registry import get_adapter
from ..pipeline.codegen import generate_patch, render_preview, validate_patch
from ..quota import check_quota, consume_quota, log_llm_call
from ..schemas import CodeAdoptIn, CodeGenIn
from .personas import _detail, _owned, ensure_active

router = APIRouter(prefix="/codegen", tags=["codegen"], dependencies=[Depends(get_current_user)])


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _public(row) -> Dict[str, Any]:
    patch = json.loads(row["patch_json"])
    return {
        "id": row["id"],
        "persona_id": row["persona_id"],
        "title": patch.get("title") or "",
        "summary": patch.get("summary") or "",
        "status": row["status"],
        "model": row["model"],
        "valid": json.loads(row["report_json"]).get("valid", False),
        "created_at": row["created_at"],
        "patch": patch,
        "preview_html": render_preview(patch),
    }


@router.post("/build")
async def build_patch(
    body: CodeGenIn,
    user=Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """对已有 active 人格编译界面补丁。生成一次草稿版本，返回补丁 + 校验报告 + 预览 HTML。"""
    check_quota(conn, user, "gen")
    row = _owned(conn, body.persona_id, user["id"])
    ensure_active(row)
    spec = json.loads(row["spec_json"])
    adapter = get_adapter("engineer")
    started = time.monotonic()

    patch, needs_review, report, model = await generate_patch(adapter, spec, body.request)

    version_id = str(uuid.uuid4())
    now = _utcnow()
    conn.execute(
        "INSERT INTO code_versions (id, user_id, persona_id, title, summary, patch_json, report_json, model, status, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            version_id, user["id"], body.persona_id, patch.get("title", ""), patch.get("summary", ""),
            json.dumps(patch, ensure_ascii=False), json.dumps(report, ensure_ascii=False), model,
            "draft", now,
        ),
    )
    consume_quota(conn, user["id"], "gen")
    log_llm_call(
        conn, user["id"], "codegen", adapter.name, model,
        int((time.monotonic() - started) * 1000),
        "fallback" if needs_review else "ok", "",
    )
    return {
        "version_id": version_id,
        "needs_review": needs_review,
        "report": report,
        "model": model,
        "patch": patch,
        "preview_html": render_preview(patch),
    }


@router.get("/list")
async def list_versions(
    persona_id: str,
    user=Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    rows = conn.execute(
        "SELECT * FROM code_versions WHERE user_id=? AND persona_id=? ORDER BY created_at DESC LIMIT 30",
        (user["id"], persona_id),
    ).fetchall()
    return {"items": [_public(r) for r in rows]}


@router.get("/current")
async def current_version(
    persona_id: str,
    user=Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    row = conn.execute(
        "SELECT * FROM code_versions WHERE user_id=? AND persona_id=? AND status='adopted'"
        " ORDER BY created_at DESC LIMIT 1",
        (user["id"], persona_id),
    ).fetchone()
    return {"current": _public(row) if row else None}


@router.post("/adopt")
async def adopt(
    body: CodeAdoptIn,
    user=Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """采用草稿：先校验补丁合法，再把同人格旧 adopted 归档，草稿转 adopted。"""
    ensure_active(_owned(conn, body.persona_id, user["id"]))
    target = conn.execute(
        "SELECT * FROM code_versions WHERE id=? AND user_id=? AND persona_id=?",
        (body.version_id, user["id"], body.persona_id),
    ).fetchone()
    if target is None:
        raise ApiError(404, "VERSION_NOT_FOUND", "补丁版本不存在")
    patch = json.loads(target["patch_json"])
    valid, report = validate_patch(patch)
    if not valid:
        raise ApiError(422, "INVALID_PATCH", "补丁未通过静态校验，不能采用", {"violations": report["violations"]})

    conn.execute(
        "UPDATE code_versions SET status='archived' WHERE persona_id=? AND status='adopted' AND id<>?",
        (body.persona_id, body.version_id),
    )
    conn.execute("UPDATE code_versions SET status='adopted' WHERE id=?", (body.version_id,))

    # patch 写回 spec_json 的可选字段：不新增 personas 列，详情接口自动带回，聊天/导出零影响。
    row = _owned(conn, body.persona_id, user["id"])
    spec = json.loads(row["spec_json"])
    spec["code_patch"] = patch
    conn.execute(
        "UPDATE personas SET spec_json=?, updated_at=? WHERE id=?",
        (json.dumps(spec, ensure_ascii=False), _utcnow(), body.persona_id),
    )
    return {"ok": True, "version": _public(target), "persona": _detail(conn, body.persona_id, user["id"])}


@router.post("/rollback")
async def rollback(
    body: CodeGenIn,
    user=Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """回滚：把当前 adopted 归档，恢复到骨架装配（移除 spec_json.code_patch）。"""
    ensure_active(_owned(conn, body.persona_id, user["id"]))
    adopted = conn.execute(
        "SELECT id FROM code_versions WHERE persona_id=? AND status='adopted' ORDER BY created_at DESC LIMIT 1",
        (body.persona_id,),
    ).fetchone()
    if adopted:
        conn.execute("UPDATE code_versions SET status='archived' WHERE id=?", (adopted["id"],))
    row = _owned(conn, body.persona_id, user["id"])
    spec = json.loads(row["spec_json"])
    spec.pop("code_patch", None)
    conn.execute(
        "UPDATE personas SET spec_json=?, updated_at=? WHERE id=?",
        (json.dumps(spec, ensure_ascii=False), _utcnow(), body.persona_id),
    )
    return {"ok": True, "current": None}
