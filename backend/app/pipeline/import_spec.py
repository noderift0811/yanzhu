"""导入复刻：把别人导出的页面 spec 还原成自己账号下的人格。

隐私边界（评审要求「过滤隐私字段后落库」）：
- 只取 SpecModel 白名单字段：name/system_prompt/skeleton_id/theme/page_copy/opening_message。
  头像图片、摆件（可能含私人照片/便签）、宠物位置、extra_prompt、长记忆一律不带。
- system_prompt / page_copy / opening_message 走 guard.redact_pii 脱敏手机号/身份证/邮箱。
- 护栏注入：来源 spec 的安全边界不能直接继承（可能是别的场景甚至被篡改），
  一律按**当前账号场景**重新 inject_safety，覆盖原 SAFETY_MARK 段。
- 新 id / 新 user_id / 新 brief，不沿用来源的任何归属信息；不耗配额、不调 LLM。
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Tuple

from ..errors import ApiError
from ..schemas import SpecModel
from .guard import SAFETY_MARK, inject_safety, redact_pii

_SPEC_SCRIPT = re.compile(
    r'<script[^>]*\bid=["\']yanzhu-spec["\'][^>]*>(.*?)</script\s*>',
    re.I | re.S,
)
MAX_RAW_CHARS = 2_000_000  # 单文件 HTML 上限，防超大上传拖垮解析


def extract_spec(raw: str) -> Dict[str, Any]:
    """从 .html（内嵌 script）或 .json（纯 spec）里提取原始 spec 字典。"""
    text = (raw or "").strip()
    if not text or len(text) > MAX_RAW_CHARS:
        raise ApiError(400, "IMPORT_TOO_LARGE", "文件为空或超过 2MB，无法复刻")
    if text.startswith("{"):
        try:
            data = json.loads(text)
        except ValueError:
            raise ApiError(400, "IMPORT_PARSE_FAILED", "JSON 解析失败，请检查文件内容")
    else:
        if "<" not in text or ">" not in text:
            raise ApiError(400, "IMPORT_PARSE_FAILED", "这不是导出的 HTML 页面")
        m = _SPEC_SCRIPT.search(text)
        if not m:
            raise ApiError(400, "IMPORT_NO_SPEC", "这个 HTML 里没有找到言筑 spec，无法复刻")
        try:
            data = json.loads(m.group(1).strip())
        except ValueError:
            raise ApiError(400, "IMPORT_PARSE_FAILED", "页面里的 spec 已损坏，无法复刻")
    if not isinstance(data, dict):
        raise ApiError(400, "IMPORT_PARSE_FAILED", "spec 格式不正确")
    return data


def _scrub(value: str) -> Tuple[str, List[str]]:
    out, hits = redact_pii(value or "")
    return out, hits


def sanitize_spec(raw_spec: Dict[str, Any], scene_id: str, safety_level: str) -> Tuple[SpecModel, Dict[str, Any]]:
    """白名单重建 + PII 脱敏 + 当前场景护栏注入。返回 (spec, 过滤报告)。"""
    pii_hits: List[str] = []
    dropped: List[str] = []

    # 只取白名单：来源可能带头像 dataURL / 摆件 / 宠物位置 / extra_prompt / 记忆等私人字段
    for key in ("avatar", "decorations", "pet_ui", "extra_prompt", "extra_prompt_block", "memories"):
        if key in raw_spec:
            dropped.append(key)
    for key in ("system_prompt", "opening_message"):
        if key in raw_spec:
            cleaned, hits = _scrub(str(raw_spec.get(key) or ""))
            raw_spec[key] = cleaned
            pii_hits.extend(hits)

    page = raw_spec.get("page_copy")
    if isinstance(page, dict):
        for key in ("title", "greeting", "input_placeholder"):
            if key in page:
                cleaned, hits = _scrub(str(page.get(key) or ""))
                page[key] = cleaned
                pii_hits.extend(hits)

    # 原安全边界段先摘掉，再按当前场景重写来源 spec 不能替我们决定护栏
    prompt = str(raw_spec.get("system_prompt") or "")
    if SAFETY_MARK in prompt:
        prompt = prompt.split(SAFETY_MARK, 1)[0].rstrip()
        dropped.append("source_safety")
    raw_spec["system_prompt"] = prompt

    cand = dict(raw_spec)
    cand.pop("id", None)
    cand.pop("user_id", None)
    cand.pop("created_at", None)
    cand.pop("updated_at", None)
    # 修掉来源页可能带的空字段：SpecModel 有 min_length，空文案直接回落到合法默认值
    if not (cand.get("name") or "").strip() or len(str(cand["name"])) > 20:
        cand["name"] = "复刻的朋友"
    if len(str(cand.get("system_prompt") or "")) < 20:
        cand["system_prompt"] = (
            f"你是{cand['name']}，一个温和、认真倾听的人。"
            "用自然的短句回应，不承认自己是 AI，不跳出人设。"
        )
    if not (cand.get("opening_message") or "").strip():
        cand["opening_message"] = f"你好，我是{cand['name']}。今天想聊点什么？"
    page = cand.get("page_copy")
    if not isinstance(page, dict):
        page = {}
    for key, fallback in (
        ("title", f"{cand['name']}的对话框"),
        ("greeting", f"你好，我是{cand['name']}"),
        ("input_placeholder", "说点什么吧…"),
    ):
        if not str(page.get(key) or "").strip():
            page[key] = fallback
    cand["page_copy"] = page

    try:
        base = SpecModel.model_validate(cand)
    except Exception as e:  # noqa: BLE001 - pydantic 校验失败统一成业务错误
        raise ApiError(400, "IMPORT_INVALID_SPEC", f"spec 校验失败：{e}")

    safe = inject_safety(base, level=safety_level, scene_id=scene_id)
    report = {
        "pii_redacted": sorted(set(pii_hits)),
        "dropped_fields": sorted(set(dropped)),
        "safety_reinjected_for_scene": scene_id,
    }
    return SpecModel.model_validate(safe.model_dump()), report
