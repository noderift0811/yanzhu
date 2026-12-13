"""AI 装修师配色锁定验收：用户明说不动配色时，出参主题必须与请求主题逐字段一致。

不用起服务也能跑：直接测 decorate 纯函数。HTTP 实测见 pf-deco-preview.mjs（E2E）。
"""
import json
import os
import urllib.error
import urllib.request

from app.pipeline.decorate import wants_unchanged_theme, resolve_theme
from app.schemas import DecorateIn, ThemeModel

passed = failed = 0


def check(label, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("  PASS", label)
    else:
        failed += 1
        print("  FAIL", label, detail)


BASE = {
    "primary": "#8a7250", "bg": "#faf6ee", "surface": "#fffdf7",
    "text": "#4a3f33", "accent": "#c9a06a", "font_style": "serif", "decoration": "paper",
}
CHANGED = dict(BASE, primary="#846d4c", text="#3e352b", accent="#b48341")

print("== 1. 意图识别 ==")
CASES = [
    ("底色不用改，在右上角放一朵小花", True),
    ("配色不变，加颗星星", True),
    ("颜色别动，只添朵花", True),
    ("保持现在的颜色，放个爱心", True),
    ("不要改配色，加片叶子", True),
    ("只放一朵小花", True),
    ("深夜咖啡馆的暖色调", False),
    ("换成清爽冷调", False),
    ("在页面上放一朵小花", False),
    ("配色改成蓝色", False),
]
for text, want in CASES:
    check(f"识别：{text}", wants_unchanged_theme(text) is want)

print("== 2. 出参锁定 ==")
base_theme = ThemeModel.model_validate(BASE)
changed_theme = ThemeModel.model_validate(CHANGED)
for text, locked in [("底色不用改，放朵花", True), ("深夜咖啡馆暖色调", False)]:
    payload = DecorateIn(request=text, theme=base_theme, skeleton_id="diary", decorations=[])
    out = resolve_theme(payload, changed_theme).model_dump()
    same = all(out.get(k) == v for k, v in BASE.items())
    check(f"{text} → {'原样' if locked else '可改'}", same is locked,
          json.dumps({k: (BASE[k], out.get(k)) for k in BASE if BASE[k] != out.get(k)}, ensure_ascii=False))

print("== 3. 锁色不被对比度护栏偷偷微调 ==")
payload = DecorateIn(request="配色别动，加个星星", theme=base_theme, skeleton_id="diary", decorations=[])
out = resolve_theme(payload, changed_theme).model_dump()
check("text 未被护栏推色", out["text"] == BASE["text"], out["text"])
check("primary 未被护栏推色", out["primary"] == BASE["primary"], out["primary"])
check("accent 未被护栏推色", out["accent"] == BASE["accent"], out["accent"])

print(f"\nRESULT {passed} pass / {failed} fail")
if failed:
    raise SystemExit(1)
