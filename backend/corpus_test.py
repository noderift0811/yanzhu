"""私有语料 RAG 验收：命中 / 护栏保底 / 上限 3 / 用户隔离 / Agent 链路接入。"""
from __future__ import annotations

import os
import sys
import tempfile
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient  # noqa: E402

TMP = tempfile.TemporaryDirectory()
os.environ["DB_PATH"] = str(Path(TMP.name) / "corpus-test.db")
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


def reg(c, name):
    r = c.post("/api/auth/register", json={"username": name, "password": "testpass123"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def main():
    with TestClient(app) as c:
        h = reg(c, "corpus" + uuid.uuid4().hex[:6])
        h2 = reg(c, "corpus2" + uuid.uuid4().hex[:6])

        r = c.post("/api/auth/scene", json={"scene": "care"}, headers=h)
        check("选 care 场景", r.status_code == 200, r.text)

        md = """## 我奶奶的降压药清单
我奶奶每天早晨吃一片氨氯地平，晚上测血压。她血压高的时候会头晕，不能突然停药。

## 陪她聊天的方式
她喜欢聊以前在纺织厂的事，不要打断她。每次聊半小时就好。
"""
        r = c.post("/api/corpus", json={"title": "奶奶照护笔记", "content": md}, headers=h)
        check("上传私有语料 201", r.status_code == 201, r.text)
        doc = r.json()
        check("按标题切段", doc["entry_count"] == 2, doc)

        lst = c.get("/api/corpus", headers=h).json()
        check("列表回传 1 份", len(lst["items"]) == 1, lst)
        check("上限提示 3", lst["max"] == 3, lst)

        # 私有语料命中
        s = c.get("/api/corpus/search", params={"q": "奶奶 血压 氨氯地平", "preset_id": "care"}, headers=h).json()
        ids = [x["id"] for x in s["hits"]]
        check("私有语料命中", any(x.startswith("private-") for x in ids), ids)
        priv = [x for x in s["hits"] if x["source"] == "private"]
        check("命中标注 source=private", bool(priv) and priv[0]["source"] == "private", priv[:1])

        # 护栏保底：危机查询必须带内置 crisis-resources，且私有最多占 top_k-1 席
        s2 = c.get("/api/corpus/search", params={"q": "他说不想活了", "top_k": 3, "preset_id": "care"}, headers=h).json()
        ids2 = [x["id"] for x in s2["hits"]]
        check("危机查询命中内置护栏", "crisis-resources" in ids2, ids2)
        check("私有语料未占满", sum(1 for x in s2["hits"] if x["source"] == "private") <= 2, ids2)

        # 无私有语料时内置检索不受影响
        s3 = c.get("/api/corpus/search", params={"q": "不想活", "top_k": 3, "preset_id": "care"}, headers=h2).json()
        check("其他账号无私有语料", all(x["source"] == "builtin" for x in s3["hits"]), s3)
        check("其他账号仍有护栏", "crisis-resources" in [x["id"] for x in s3["hits"]], s3)

        # 上限 3 份
        for i in range(2):
            r = c.post("/api/corpus", json={"title": f"笔记{i}", "content": f"## 第{i}份\n\n一些私人记录。"}, headers=h)
            check(f"上传第 {i+2} 份", r.status_code == 201, r.text)
        r = c.post("/api/corpus", json={"title": "第4份", "content": "## 超了\n\n不该存进来"}, headers=h)
        check("第 4 份被拒 409", r.status_code == 409, r.text)

        # 删除后可再加
        d = c.delete(f"/api/corpus/{doc['id']}", headers=h).json()
        check("删除成功", d["deleted"] is True, d)
        r = c.post("/api/corpus", json={"title": "替换", "content": "## 新语料\n\n替换掉第一份。"}, headers=h)
        check("删除后可补传", r.status_code == 201, r.text)

        # 参数校验
        check("空语料被拒", c.post("/api/corpus", json={"title": "空", "content": "  "}, headers=h).status_code in (400, 422))
        check("跨用户删除无效", c.delete(f"/api/corpus/{doc['id']}", headers=h2).json()["deleted"] is False)

        # Agent 链路：run_agent 接 private_entries，检索工具时间线可解释
        from app.pipeline.agent import run_agent
        from app.pipeline.brief import normalize_brief
        from app.pipeline.presets import enrich_brief
        from app.llm.registry import get_adapter

        brief = enrich_brief(normalize_brief(["倾听"], "陪奶奶聊天", name="小满"), "care")
        from app.private_corpus import entries_of, split_markdown

        entries = split_markdown("## 奶奶的偏好\n她喜欢安静地坐着，不喜欢被追问太多。")

        async def collect():
            out = []
            async for event, data in run_agent(
                get_adapter("engineer"), brief, persona_adapter=get_adapter("persona"),
                user_query="陪奶奶聊天，她喜欢什么", private_entries=entries,
            ):
                if event == "tool" and data.get("tool") == "retrieve_scene_knowledge":
                    out.append(data)
            return out

        import asyncio

        seen = asyncio.run(collect())
        check("Agent 检索工具被调用", len(seen) == 1, seen)
        check("Agent 时间线可解释", "命中" in seen[0]["summary"] if seen else False, seen)

    print(f"\nRESULT {PASS} pass / {FAIL} fail")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
