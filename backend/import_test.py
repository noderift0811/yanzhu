"""导入复刻验收：白名单过滤 / PII 脱敏 / 场景护栏重置 / 不耗配额 / 新归属。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient  # noqa: E402

TMP = tempfile.TemporaryDirectory()
os.environ["DB_PATH"] = str(Path(TMP.name) / "import-test.db")
os.environ["RATE_LIMIT_DISABLED"] = "true"

from app.main import app  # noqa: E402

PASS = 0
FAIL = 0


def check(label, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  PASS", label)
    else:
        FAIL += 1
        print("  FAIL", label, detail)


def register(c, name):
    r = c.post("/api/auth/register", json={"username": name, "password": "testpass123"})
    assert r.status_code == 201, r.text
    tok = r.json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def wrap(spec):
    return (
        "<!DOCTYPE html><html><body><p>静态页面</p>"
        '<script type="application/json" id="yanzhu-spec">'
        + json.dumps(spec, ensure_ascii=False).replace("<", "\\u003c")
        + "</script></body></html>"
    )


SRC = {
    "name": "小满",
    "system_prompt": "你是小满，总是认真听人说话。联系方式 13812345678，邮箱 a@b.com，身份证 110101199003078888。",
    "skeleton_id": "diary",
    "theme": {
        "primary": "#243b53", "bg": "#f5f2eb", "surface": "#ffffff",
        "text": "#1f2328", "accent": "#c05f45", "font_style": "serif", "decoration": "paper",
    },
    "page_copy": {
        "title": "小满的房间", "greeting": "你好，我是小满", "input_placeholder": "说点什么…",
    },
    "opening_message": "你来了，先坐一会儿。",
    "avatar": {"mode": "image", "image": "data:image/png;base64,AAAA"},
    "decorations": [{"id": "d1", "type": "note", "x": 10, "y": 20, "text": "我妈下周手术"}],
    "pet_ui": {"hidden": True, "x": 50, "y": 50},
    "extra_prompt": "用户是我的好朋友",
    "memories": [{"fact": "我妈下周手术"}],
    "id": "victim-id", "user_id": "someone-else",
}


def main():
    with TestClient(app) as c:
        h = register(c, "importer" + uuid.uuid4().hex[:6])
        h2 = register(c, "importer2" + uuid.uuid4().hex[:6])

        # 场景需要先选，导入按当前场景重注入护栏
        r = c.post("/api/auth/scene", json={"scene": "care"}, headers=h)
        check("选 care 场景", r.status_code == 200, r.text)

        raw = wrap(SRC)
        p = c.post("/api/imports/preview", json={"raw": raw}, headers=h)
        check("HTML 预览 200", p.status_code == 200, p.text)
        d = p.json()
        check("预览保留骨架", d["spec"]["skeleton_id"] == "diary", d)
        check("预览保留主题", d["spec"]["theme"]["primary"] == "#243b53", d)
        check("PII 标记含手机", "phone" in d["report"]["pii_redacted"], d["report"])
        check("PII 标记含邮箱", "email" in d["report"]["pii_redacted"], d["report"])
        check("PII 标记含身份证", "id_card" in d["report"]["pii_redacted"], d["report"])
        check("过滤私人字段", set(["avatar", "decorations", "pet_ui", "extra_prompt", "memories"]).issubset(set(d["report"]["dropped_fields"])), d["report"])
        check("预览不落库", c.get("/api/personas", headers=h).json()["active_count"] == 0)

        # replicate
        r = c.post("/api/imports/replicate", json={"raw": raw}, headers=h)
        check("复刻落库 201", r.status_code == 201, r.text)
        persona = r.json()
        pid = persona["id"]
        check("新 id 不沿用来源", pid not in ("victim-id", "someone-else"), pid)
        check("护栏按当前场景重注入", persona["safety_marked"] is True, persona)
        check("护栏为 care 专属", "陪伴位" in persona["spec"]["system_prompt"], persona["spec"]["system_prompt"][-200:])

        detail = c.get(f"/api/personas/{pid}", headers=h).json()
        spec = detail["spec"]
        check("落库 PII 已脱敏", "13812345678" not in spec["system_prompt"] and "a@b.com" not in spec["system_prompt"], spec["system_prompt"])
        check("头像回落默认", spec.get("avatar", {}).get("mode", "auto") == "auto", spec.get("avatar"))
        check("名字保留", spec["name"] == "小满", spec["name"])

        me = c.get("/api/auth/me", headers=h).json()
        check("不耗生成配额", me["quota_gen_used"] == 0, me)
        check("自动设为主页面", me["primary_persona_id"] == pid, me)

        # 其他账号无法看到这份人格
        check("归属隔离", c.get(f"/api/personas/{pid}", headers=h2).status_code == 404)

        # 纯 JSON 输入
        r2 = c.post("/api/imports/replicate", json={"raw": json.dumps(SRC, ensure_ascii=False)}, headers=h)
        check("纯 JSON 也能复刻", r2.status_code == 201, r2.text)

        # 非法输入
        check("空文件被拒", c.post("/api/imports/preview", json={"raw": "  "}, headers=h).status_code in (400, 422))
        bad = wrap({"name": "X", "skeleton_id": "no-such-skeleton"})
        check("非法骨架被拒", c.post("/api/imports/preview", json={"raw": bad}, headers=h).status_code == 400)
        no_spec = "<html><body>没有 spec</body></html>"
        check("无 spec 的 HTML 被拒", c.post("/api/imports/preview", json={"raw": no_spec}, headers=h).status_code == 400)

    print(f"\nRESULT {PASS} pass / {FAIL} fail")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
