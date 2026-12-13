"""代码生成闭环测试：静态校验规则 + 生成 → 采用 → 回滚 → 版本历史。

不接密钥也能跑（MockAdapter.chat_json_schema 走确定性模板）。
需要先启动后端 8100。连跑多个测试会触发注册限流，用 RATE_LIMIT_DISABLED=true 启服务。
"""
import json
import os
import sys
import urllib.request

BASE = os.environ.get("YANZHU_API", "http://127.0.0.1:8100/api")
USER = f"cguser{sys.argv[1] if len(sys.argv) > 1 else '01'}"
PWD = "test123456"
passed = failed = 0


def call(method, path, body=None, token=None, expect=200, quiet=False):
    global passed, failed
    req = urllib.request.Request(BASE + path, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-Yanzhu-Token", token)
    data = json.dumps(body).encode() if body is not None else None
    try:
        with urllib.request.urlopen(req, data=data) as resp:
            payload = json.loads(resp.read().decode() or "{}")
            ok = resp.status == expect
    except urllib.error.HTTPError as e:
        payload = json.loads(e.read().decode() or "{}")
        ok = e.code == expect
    if quiet:
        return payload
    mark = "PASS" if ok else "FAIL"
    if ok:
        passed += 1
    else:
        failed += 1
    print(f"[{mark}] {method} {path} -> {payload if not ok else 'ok'}")
    return payload


# ---- 1. 纯函数级静态校验（不需要服务）----
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app.pipeline.codegen import fallback_patch, render_preview, validate_patch  # noqa: E402

spec = {
    "name": "苏桃", "skeleton_id": "diary",
    "theme": {"primary": "#e8a0bf", "bg": "#fdf6f4", "surface": "#ffffff", "text": "#5c4a4a", "accent": "#c98bb0"},
    "page_copy": {"title": "苏桃的小屋", "greeting": "你好呀", "input_placeholder": "说点什么…"},
    "opening_message": "…你好…",
    "system_prompt": "你是苏桃。",
}
ok, report = validate_patch(fallback_patch(spec))
check = ("PASS" if ok else "FAIL")
print(f"[{check}] 兜底补丁通过静态校验 -> {report['violations']}")
passed += 1 if ok else 0
failed += 0 if ok else 1

bad = fallback_patch(spec)
bad["html"] = '<div class="yz-page"><script>alert(1)</script></div>'
ok2, report2 = validate_patch(bad)
blocked = (not ok2) and any("script" in v for v in report2["violations"])
check = "PASS" if blocked else "FAIL"
print(f"[{check}] 恶意 script 被拦截 -> {report2['violations']}")
passed += 1 if blocked else 0
failed += 0 if blocked else 1

bad2 = fallback_patch(spec)
bad2["html"] = '<div class="yz-page"><a href="javascript:alert(1)">x</a></div>'
ok3, report3 = validate_patch(bad2)
blocked2 = (not ok3) and any("javascript" in v for v in report3["violations"])
check = "PASS" if blocked2 else "FAIL"
print(f"[{check}] javascript: 协议被拦截 -> {report3['violations']}")
passed += 1 if blocked2 else 0
failed += 0 if blocked2 else 1

preview = render_preview(fallback_patch(spec))
has_vars = "--yz-primary:" in preview and "<!doctype html>" in preview.lower()
check = "PASS" if has_vars else "FAIL"
print(f"[{check}] 预览文档含主题变量与 doctype")
passed += 1 if has_vars else 0
failed += 0 if has_vars else 1

# ---- 2. 端到端：注册 → 建人格 → 生成 → 采用 → 历史 → 回滚 ----
existing = call("POST", "/auth/login", {"username": USER, "password": PWD}, quiet=True)
if existing.get("access_token"):
    access = existing["access_token"]
else:
    access = call("POST", "/auth/register", {"username": USER, "password": PWD}, expect=201)["access_token"]
persona = call("POST", "/personas", {"tags": ["内向", "害羞"], "free_text": "安静"}, token=access, expect=201)
pid = persona["id"]

built = call("POST", "/codegen/build", {
    "persona_id": pid,
    "request": "把主区域改成更宽的单栏，标题放大",
}, token=access)
vid = built.get("version_id")
assert built.get("patch") and built.get("preview_html"), "生成结果缺补丁或预览"
assert built.get("report", {}).get("valid"), "生成补丁未通过校验"

listed = call("GET", f"/codegen/list?persona_id={pid}", token=access)
assert any(v["id"] == vid and v["status"] == "draft" for v in listed["items"]), "草稿版本未入库"

adopted = call("POST", "/codegen/adopt", {"persona_id": pid, "version_id": vid}, token=access)
assert adopted.get("persona", {}).get("spec", {}).get("code_patch"), "采用后 spec_json 未写回补丁"

current = call("GET", f"/codegen/current?persona_id={pid}", token=access)
assert current.get("current") and current["current"]["id"] == vid, "当前版本不是已采纳版本"

rollback = call("POST", "/codegen/rollback", {"persona_id": pid}, token=access)
assert rollback.get("ok"), "回滚失败"
after = call("GET", f"/personas/{pid}", token=access)
assert "code_patch" not in after["spec"], "回滚后 spec_json 仍含补丁"

print(f"\n通过 {passed} 项，失败 {failed} 项")
sys.exit(1 if failed else 0)
