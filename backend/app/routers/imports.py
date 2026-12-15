from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Dict

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..db import get_db
from ..deps import get_current_user
from ..pipeline.assemble import spec_columns
from ..pipeline.brief import normalize_brief
from ..pipeline.guard import SAFETY_MARK
from ..pipeline.import_spec import extract_spec, sanitize_spec
from ..pipeline.presets import get_preset
from ..schemas import SpecModel
from ..scenes import scene_of

router = APIRouter(prefix="/imports", tags=["imports"], dependencies=[Depends(get_current_user)])


class ImportIn(BaseModel):
    raw: str = Field(min_length=10, max_length=2_000_000)
    # 复刻时用户可改名（可选），不传沿用来源名
    name: str | None = Field(default=None, min_length=1, max_length=20)


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@router.post("/preview")
def preview(body: ImportIn, user: sqlite3.Row = Depends(get_current_user)) -> Dict[str, Any]:
    """先解析并脱敏预览，不落库、不耗配额：让用户在复刻前看清会带走什么。"""
    data = extract_spec(body.raw)
    preset = get_preset(scene_of(user))
    spec, report = sanitize_spec(data, scene_of(user), preset["safety_level"])
    if body.name:
        spec = spec.model_copy(update={"name": body.name})
    return {"spec": spec.model_dump(), "report": report}


@router.post("/replicate", status_code=201)
def replicate(
    body: ImportIn,
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> Dict[str, Any]:
    """一键复刻：生成新人格（新 id / 新归属），不调 LLM、不耗配额。"""
    data = extract_spec(body.raw)
    scene_id = scene_of(user)
    preset = get_preset(scene_id)
    spec, report = sanitize_spec(data, scene_id, preset["safety_level"])
    if body.name:
        spec = spec.model_copy(update={"name": body.name})

    name = spec.name
    brief = normalize_brief([], f"由朋友分享的页面复刻：{name}", name=name)
    pid, now = str(uuid.uuid4()), _utcnow()
    cols = spec_columns(spec)
    conn.execute(
        "INSERT INTO personas (id, user_id, name, keywords_json, brief_json, spec_json,"
        " skeleton_id, theme_json, status, scene_id, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            pid, user["id"], name,
            json.dumps(brief, ensure_ascii=False),
            json.dumps(brief, ensure_ascii=False),
            cols["spec_json"], cols["skeleton_id"], cols["theme_json"],
            "active", scene_id, now, now,
        ),
    )
    if not user["primary_persona_id"]:
        conn.execute("UPDATE users SET primary_persona_id=? WHERE id=?", (pid, user["id"]))
    row = conn.execute("SELECT * FROM personas WHERE id=?", (pid,)).fetchone()
    return {
        "id": pid,
        "name": name,
        "skeleton_id": cols["skeleton_id"],
        "scene_id": scene_id,
        "report": report,
        "safety_marked": SAFETY_MARK in spec.system_prompt,
        "spec": SpecModel.model_validate(json.loads(cols["spec_json"])).model_dump(),
    }
