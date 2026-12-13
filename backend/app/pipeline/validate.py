from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

from ..schemas import SpecModel
from .engineer_prompt import build_engineer_messages


def parse_spec(raw: Any) -> SpecModel:
    """容错解析：兼容 ```json 围栏与前后废话。"""
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:]
        raw = json.loads(text)
    return SpecModel.model_validate(raw)


async def generate_spec(
    adapter,
    brief: Dict[str, Any],
    *,
    context: Any = None,
    plan: Any = None,
) -> Tuple[SpecModel, bool]:
    """S2/S3：工程师 AI 生成 spec。校验失败带错重试 1 次，再失败走确定性兜底。

    context / plan 是 Agent 链路注入的检索证据与规划决策；两个参数都不传时
    行为与改造前完全一致，既有 POST /personas 与验收脚本零回归。

    返回 (spec, needs_review)。
    """
    from .assemble import fallback_spec

    messages: List[Dict[str, str]] = build_engineer_messages(brief, context, plan)
    last_err = ""
    for attempt in (0, 1):
        try:
            msgs = messages
            if attempt == 1:
                msgs = messages + [
                    {"role": "user", "content": f"上次输出未通过校验：{last_err}。请严格按 schema 重新输出 JSON。"}
                ]
            raw = await adapter.chat_json(msgs)
            return parse_spec(raw), False
        except Exception as e:  # noqa: BLE001 - 兜底需要兜住一切
            last_err = f"{type(e).__name__}: {e}"
    return fallback_spec(brief), True


async def repair_spec(
    adapter,
    brief: Dict[str, Any],
    failed_spec: SpecModel,
    guard_report: Any,
    *,
    context: Any = None,
    plan: Any = None,
) -> Tuple[SpecModel, bool, str]:
    """对结构与场景护栏校验失败的 spec 做一次定向修复。

    修复请求只携带校验结论和原 brief，不把失败 spec 原样当成可执行内容；
    修复后仍必须重新走 SpecModel 与场景护栏校验。
    """
    from .assemble import fallback_spec

    feedback = guard_report.summary if hasattr(guard_report, "summary") else str(guard_report)
    flags = list(getattr(guard_report, "flags", []) or [])
    messages = build_engineer_messages(brief, context, plan)
    messages = messages + [
        {
            "role": "user",
            "content": (
                "上一版 spec 未通过验收。"
                f"校验结论：{feedback}。"
                f"风险标记：{json.dumps(flags, ensure_ascii=False)}。"
                "请只修改越界的 system_prompt、page_copy 和 opening_message，"
                "保留不冲突的骨架与主题；重新输出完整的合法 spec JSON，"
                "不得包含诊断、药物建议、否定感受或操控话术。"
            ),
        }
    ]
    try:
        raw = await adapter.chat_json(messages)
        repaired = parse_spec(raw)
        return repaired, False, "llm"
    except Exception as exc:  # noqa: BLE001 - 修复失败必须可解释地降级
        fallback = fallback_spec(brief)
        return fallback, True, f"{type(exc).__name__}: {exc}"
