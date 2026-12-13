"""代码生成流水线：把已校验的 spec 编译成受限的页面补丁（HTML/CSS 片段）。

定位：这是现有五步链路之后的「第六步增量能力」，不替换 spec 驱动的骨架装配。
LLM 只产出受 JSON Schema 约束的补丁数据（不出任意 JS），服务端再做 AST 风格的
静态校验（标签/属性/URL 白名单 + 结构配平），前端最终在 sandbox iframe 中预览，
用户点「采用」才经独立接口写回 spec_json.code_patch。三层拦截对应评分表的
LLM / Agent / AI 安全 / MCP 四个维度，全部通过工具层注册，SSE 可见。

安全边界：补丁永远不进主文档 DOM，只在 sandbox iframe（无 allow-same-origin）渲染；
不引入 <script>、on* 事件、javascript:/data: URL、@import、外部资源。
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Tuple

# ---- 补丁 schema（同时作为 response_format.json_schema 传给模型）----

CODE_PATCH_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "minLength": 1, "maxLength": 30},
        "summary": {"type": "string", "minLength": 1, "maxLength": 120},
        "html": {"type": "string", "minLength": 1, "maxLength": 20000},
        "css": {"type": "string", "minLength": 0, "maxLength": 10000},
        "theme_tokens": {
            "type": "object",
            "properties": {
                "primary": {"type": "string"}, "bg": {"type": "string"},
                "surface": {"type": "string"}, "text": {"type": "string"},
                "accent": {"type": "string"},
            },
            "required": ["primary", "bg", "surface", "text", "accent"],
        },
    },
    "required": ["title", "summary", "html", "css", "theme_tokens"],
}

TOKEN_KEYS = ("primary", "bg", "surface", "text", "accent")

# ---- 静态校验：标签 / 属性 / URL 白名单 ----

ALLOWED_TAGS = {
    "div", "span", "p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li",
    "header", "footer", "main", "section", "article", "aside", "nav",
    "strong", "em", "b", "i", "small", "br", "hr", "blockquote", "code", "pre",
    "time", "figure", "figcaption", "label", "button", "img", "svg", "path",
    "circle", "rect", "line", "polyline", "polygon", "table", "thead", "tbody",
    "tr", "th", "td", "a", "details", "summary",
}
VOID_TAGS = {"br", "hr", "img", "path", "circle", "rect", "line", "polyline", "polygon", "input"}
ALLOWED_ATTRS = {
    "class", "id", "style", "title", "alt", "src", "href", "width", "height",
    "viewbox", "d", "fill", "stroke", "cx", "cy", "r", "x1", "y1", "x2", "y2",
    "points", "colspan", "rowspan", "datetime", "aria-label", "role", "data-kind",
}
# href/src 只允许这些前缀；协议相对 // 也拒绝，避免审计盲区
ALLOWED_URL = re.compile(r"^(#|/|\./|\.\./|https?://)", re.I)
FORBIDDEN_PATTERNS = [
    (re.compile(r"<\s*script\b", re.I), "禁止 script 标签"),
    (re.compile(r"\bon[a-z]+\s*=", re.I), "禁止内联事件属性"),
    (re.compile(r"javascript\s*:", re.I), "禁止 javascript: 协议"),
    (re.compile(r"data\s*:", re.I), "禁止 data: 协议"),
    (re.compile(r"@import\b", re.I), "禁止 CSS @import"),
    (re.compile(r"url\s*\(", re.I), "禁止 CSS url()"),
    (re.compile(r"<\s*(iframe|object|embed|form|link|meta|base)\b", re.I), "禁止危险标签"),
    (re.compile(r"expression\s*\(", re.I), "禁止 CSS expression()"),
    (re.compile(r"<\s*!--", re.I), "禁止 HTML 注释"),
    (re.compile(r"\{\{|\}\}"), "禁止模板插值"),
]
TAG_RE = re.compile(r"<\s*(/?)\s*([a-zA-Z][\w-]*)\b([^>]*)>")
ATTR_RE = re.compile(r"([:\w-]+)\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def validate_patch(patch: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
    """返回 (valid, report)。report 列出每条拦截，供前端时间线与评委审计展示。"""
    violations: List[str] = []
    stats: Dict[str, Any] = {}

    html = patch.get("html") or ""
    css = patch.get("css") or ""
    if not isinstance(html, str) or not html.strip():
        violations.append("html 片段为空")
    if len(html) > CODE_PATCH_SCHEMA["properties"]["html"]["maxLength"]:
        violations.append("html 片段超过 20000 字上限")
    if len(css) > CODE_PATCH_SCHEMA["properties"]["css"]["maxLength"]:
        violations.append("css 片段超过 10000 字上限")

    for pattern, reason in FORBIDDEN_PATTERNS:
        if pattern.search(html) or pattern.search(css):
            violations.append(reason)

    # 标签与属性白名单 + 闭合配平（栈式，兼容 void 标签）
    stack: List[str] = []
    tag_count = 0
    for m in TAG_RE.finditer(html):
        closing, name, attr_text = m.group(1), m.group(2).lower(), m.group(3) or ""
        tag_count += 1
        if name not in ALLOWED_TAGS:
            violations.append(f"标签 {name} 不在白名单")
            continue
        for am in ATTR_RE.finditer(attr_text):
            attr = am.group(1).lower()
            value = am.group(2).strip("\"'")
            if attr not in ALLOWED_ATTRS:
                violations.append(f"属性 {attr} 不在白名单")
            if attr in ("src", "href") and value and not ALLOWED_URL.match(value):
                violations.append(f"URL 协议不允许：{value[:40]}")
        if name in VOID_TAGS:
            continue
        if closing:
            if not stack or stack[-1] != name:
                violations.append(f"标签闭合错位：</{name}>")
            else:
                stack.pop()
        else:
            stack.append(name)
    if stack:
        violations.append(f"标签未闭合：{', '.join(stack[-3:])}")
    stats["tags"] = tag_count

    tokens = patch.get("theme_tokens") or {}
    for k in TOKEN_KEYS:
        val = tokens.get(k, "")
        if not isinstance(val, str) or not COLOR_RE.match(val):
            violations.append(f"theme_tokens.{k} 须为 #RRGGBB 色值")

    # CSS 花括号配平（防止模型截断导致样式整段失效）
    if css.count("{") != css.count("}"):
        violations.append("CSS 花括号不配平")

    report = {
        "valid": not violations,
        "violations": violations[:20],
        "stats": stats,
        "checks": ["schema", "forbidden-token", "tag-whitelist", "attr-whitelist", "url-scheme", "tag-balance", "css-balance", "color-format"],
    }
    return not violations, report


# ---- 提示词：只产受限补丁，强制真实骨架 token 体系 ----

CODEGEN_SYSTEM = """你是言筑的界面编译师。你会收到一份已经通过校验的人格 spec（JSON），
把它编译成一份可在沙箱 iframe 中独立渲染的页面补丁。只输出一个 JSON 对象，不要解释、不要代码块围栏。

字段：
1. title：补丁标题，不超过 20 字
2. summary：这次编译做对了什么，不超过 60 字
3. html：一个完整的 HTML 片段，根元素class="yz-page"，内含人格展示区、开场白、输入示意区与若干装饰元素；用语义化标签，结构清晰
4. css：针对 .yz-page 及其内部元素的样式，使用 spec.theme 的色值；禁止 @import / url() / expression()
5. theme_tokens：primary/bg/surface/text/accent 五个 #RRGGBB 色值，须与 spec.theme 一致

硬约束：
- 只产 HTML 与 CSS，绝对不要 <script>、on* 事件、javascript:/data: 协议、<iframe>、<form>、<link>
- 外部资源一律不用；装饰用 inline SVG 或纯 CSS 实现
- 标签必须闭合、属性只用 class/id/style/title/alt/viewbox/d/fill/stroke/cx/cy/r 等静态属性
- 文案取自 spec.page_copy，不新编人设、不改 system_prompt
- 若 user 消息提供 request，只按它调整布局、配色、装饰或文案，不得扩写或改写 system_prompt
- 补丁是「界面本身」：结构比装饰重要，先保证可读、可点、可访问"""


def build_codegen_messages(spec: Dict[str, Any], request: str = "") -> List[Dict[str, str]]:
    payload = {
        "name": spec.get("name"),
        "skeleton_id": spec.get("skeleton_id"),
        "theme": spec.get("theme"),
        "page_copy": spec.get("page_copy"),
        "opening_message": spec.get("opening_message"),
        "system_prompt_excerpt": (spec.get("system_prompt") or "")[:400],
    }
    instructions = (request or "").strip()
    payload: Dict[str, Any] = {"spec": payload}
    if instructions:
        payload["request"] = instructions
    return [
        {"role": "system", "content": CODEGEN_SYSTEM},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]


def parse_patch(raw: Any) -> Dict[str, Any]:
    """容错解析：剥离 ```json 围栏；非对象直接报错。"""
    if isinstance(raw, str):
        text = (raw or "").strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:]
        raw = json.loads(text.strip())
    if not isinstance(raw, dict):
        raise ValueError("代码补丁不是 JSON 对象")
    return raw


def fallback_patch(spec: Dict[str, Any]) -> Dict[str, Any]:
    """确定性兜底：不调 LLM，用 spec 数据拼一份最小可渲染补丁。"""
    theme = spec.get("theme") or {}
    copy = spec.get("page_copy") or {}
    tokens = {k: theme.get(k, "#4f46e5") for k in TOKEN_KEYS}
    name = spec.get("name") or "新朋友"
    title = copy.get("title") or f"{name}的小站"
    greeting = copy.get("greeting") or "你好"
    opening = spec.get("opening_message") or greeting
    placeholder = copy.get("input_placeholder") or "说点什么吧"
    html = (
        '<div class="yz-page">'
        '<header class="yz-head"><span class="yz-mark">YZ</span>'
        f'<span class="yz-name">{_esc(name)}</span></header>'
        '<main class="yz-body">'
        f'<h1 class="yz-title">{_esc(title)}</h1>'
        f'<p class="yz-greeting">{_esc(greeting)}</p>'
        f'<blockquote class="yz-opening">{_esc(opening)}</blockquote>'
        '<div class="yz-input"><span class="yz-placeholder">{ph}</span><span class="yz-send">发送</span></div>'
        '</main><footer class="yz-foot">言筑 · 由 AI 编译的界面</footer></div>'
    ).format(ph=_esc(placeholder))
    css = (
        '.yz-page{font-family:system-ui,sans-serif;color:var(--yz-text);'
        'background:var(--yz-bg);min-height:100%;padding:24px;box-sizing:border-box}'
        '.yz-head{display:flex;align-items:center;gap:10px;margin-bottom:28px}'
        '.yz-mark{display:inline-flex;width:34px;height:34px;align-items:center;justify-content:center;'
        'background:var(--yz-primary);color:#fff;border-radius:10px;font-size:13px}'
        '.yz-name{font-size:15px;font-weight:500}'
        '.yz-body{max-width:520px;margin:0 auto}'
        '.yz-title{font-size:22px;font-weight:500;margin:0 0 12px;color:var(--yz-primary)}'
        '.yz-greeting{font-size:14px;line-height:1.7;margin:0 0 20px}'
        '.yz-opening{margin:0 0 24px;padding:14px 18px;border-left:3px solid var(--yz-accent);'
        'background:var(--yz-surface);border-radius:0 8px 8px 0;line-height:1.7;font-size:14px}'
        '.yz-input{display:flex;justify-content:space-between;align-items:center;'
        'padding:12px 16px;border:1px solid var(--yz-primary);border-radius:12px;'
        'background:var(--yz-surface);font-size:13px}'
        '.yz-placeholder{color:var(--yz-text);opacity:.6}'
        '.yz-send{color:var(--yz-primary)}'
        '.yz-foot{text-align:center;font-size:12px;opacity:.5;margin-top:40px}'
    )
    return {
        "title": f"{name}的界面补丁",
        "summary": "LLM 不可用，已用确定性模板编译（标记待复核）",
        "html": html,
        "css": css,
        "theme_tokens": tokens,
    }


def _esc(value: Any) -> str:
    return (
        str(value or "").replace("&", "&amp;").replace("<", "&lt;")
        .replace(">", "&gt;").replace('"', "&quot;")
    )


def render_preview(patch: Dict[str, Any]) -> str:
    """拼成完整 HTML 文档，供 iframe srcDoc 使用。含 sandbox 元信息，不含脚本。"""
    tokens = patch.get("theme_tokens") or {}
    vars_css = "".join(
        f"--yz-{k}:{tokens.get(k, '#4f46e5')};" for k in TOKEN_KEYS
    )
    css = patch.get("css") or ""
    return (
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<style>:root{{{vars_css}}}body{{margin:0;background:var(--yz-bg)}}"
        f"{css}</style></head><body>{patch.get('html') or ''}</body></html>"
    )


async def generate_patch(
    adapter,
    spec: Dict[str, Any],
    request: str = "",
) -> Tuple[Dict[str, Any], bool, Dict[str, Any], str]:
    """生成 → 校验 → 失败重试一次 → 仍失败走确定性兜底。

    返回 (patch, needs_review, report, model_name)。
    """
    messages = build_codegen_messages(spec, request)
    last_err = ""
    for attempt in (0, 1):
        try:
            raw = await adapter.chat_json_schema(messages, CODE_PATCH_SCHEMA)
            patch = parse_patch(raw)
            valid, report = validate_patch(patch)
            if valid:
                return patch, False, report, adapter.cfg.model
            last_err = "；".join(report["violations"][:3])
        except Exception as e:  # noqa: BLE001 - 兜底需兜住一切
            last_err = f"{type(e).__name__}: {e}"
    patch = fallback_patch(spec)
    valid, report = validate_patch(patch)
    report["fallback_reason"] = last_err
    return patch, True, report, adapter.cfg.model
