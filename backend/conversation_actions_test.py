"""B4 验收：会话自动标题 + 重新生成最后一条回复。

跑法（后端需已启动，建议 RATE_LIMIT_DISABLED=true）：
    python conversation_actions_test.py
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

from app.titles import DEFAULT_TITLE, auto_title

BASE = os.environ.get("YANZHU_API", "http://127.0.0.1:8100/api")
USER = f"b4user{int(time.time()) % 1000000}"
PWD = "test123456"
passed = failed = 0


def check(cond, name, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"[PASS] {name}{(' | ' + extra) if extra else ''}")
    else:
        failed += 1
        print(f"[FAIL] {name}{(' | ' + extra) if extra else ''}")


def call(method, path, body=None, token=None, expect=200):
    req = urllib.request.Request(BASE + path, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    data = json.dumps(body).encode() if body is not None else None
    try:
        with urllib.request.urlopen(req, data=data, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


def sse_events(path, body, token):
    req = urllib.request.Request(BASE + path, method="POST", data=json.dumps(body).encode())
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", f"Bearer {token}")
    events = []
    with urllib.request.urlopen(req, timeout=90) as resp:
        name = None
        for raw in resp:
            line = raw.decode().rstrip("\n")
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                events.append((name, json.loads(line[5:].strip())))
                if name == "done":
                    break
    return events


# ── 1. 纯函数：首句截断，不调模型 ──────────────────────────────
check(auto_title("我妈下周要做手术，我有点慌") == "我妈下周要做手术", "长句截到 10 字", auto_title("我妈下周要做手术，我有点慌"))
check(auto_title("下个月要考六级！有点紧张") == "下个月要考六级", "按句末标点取首句", auto_title("下个月要考六级！有点紧张"))
check(auto_title("  今天  有点累  ") == "今天 有点累", "折叠空白", auto_title("  今天  有点累  "))
check(auto_title("") == DEFAULT_TITLE, "空文本回落到默认标题")
check(auto_title("。。，") == DEFAULT_TITLE, "纯标点回落到默认标题")

# ── 2. 接口：注册 → 人格 → 会话 ──────────────────────────────
status, tokens = call("POST", "/auth/register", {"username": USER, "password": PWD}, expect=201)
check(status == 201, "注册测试账号", f"status={status}")
access = tokens.get("access_token", "")
status, persona = call("POST", "/personas", {"tags": ["内向", "笔友"], "free_text": "说话很轻"}, access, 201)
check(status == 201, "创建人格", f"status={status}")
pid = persona.get("id", "")

status, conv = call("POST", f"/personas/{pid}/conversations", {}, access, 201)
cid = conv.get("id", "")
check(conv.get("title") == DEFAULT_TITLE, "新会话默认标题", str(conv.get("title")))

# ── 3. 非流式首条消息：自动命名，且只命名一次 ────────────────
status, reply = call("POST", f"/conversations/{cid}/messages", {"content": "我妈下周要做手术，我有点慌"}, access)
title = reply.get("title")
check(status == 200 and bool(title), "首条消息返回自动标题", f"title={title}")
check(bool(title) and len(title) <= 11, "标题不超过 10 字（含省略号）", f"len={len(title or '')}")
status, listing = call("GET", f"/personas/{pid}/conversations", token=access)
saved = next((c["title"] for c in listing.get("items", []) if c["id"] == cid), None)
check(saved == title, "标题已落库", f"{saved} vs {title}")
status, reply2 = call("POST", f"/conversations/{cid}/messages", {"content": "另外我下个月还要考六级"}, access)
check(reply2.get("title") is None, "第二条消息不再改标题", str(reply2.get("title")))
status, listing2 = call("GET", f"/personas/{pid}/conversations", token=access)
saved2 = next((c["title"] for c in listing2.get("items", []) if c["id"] == cid), None)
check(saved2 == title, "已有标题保持不变", f"{saved2}")

# ── 4. SSE 发送：meta 带回标题，事件序列不回归 ───────────────
status, conv2 = call("POST", f"/personas/{pid}/conversations", {}, access, 201)
cid2 = conv2["id"]
try:
    events = sse_events(f"/conversations/{cid2}/messages/stream", {"content": "今天想聊聊学校的事"}, access)
    names = [n for n, _ in events]
    meta = next((d for n, d in events if n == "meta"), {})
    done = next((d for n, d in events if n == "done"), {})
    check(names[:1] == ["meta"] and "token" in names and names[-1] == "done", "SSE 序列仍为 meta→token→done", str(names[:4]))
    check(bool(meta.get("title")) and bool(meta.get("user_message")), "meta 带标题与用户消息", str(meta.get("title")))
    check(bool(done.get("assistant_message", {}).get("content")) and bool(done.get("quota")), "done 带回复与配额")
except Exception as e:  # noqa: BLE001
    check(False, "SSE 发送请求异常", str(e))

# ── 5. 重新生成：不改用户消息、不改标题、换掉旧回复 ─────────
status, before = call("GET", f"/conversations/{cid2}/messages", token=access)
items_before = before.get("items", [])
users_before = [m for m in items_before if m["role"] == "user"]
asst_before = [m for m in items_before if m["role"] == "assistant"]
try:
    events2 = sse_events(f"/conversations/{cid2}/messages/regenerate", {}, access)
    names2 = [n for n, _ in events2]
    meta2 = next((d for n, d in events2 if n == "meta"), {})
    check(names2[:1] == ["meta"] and "token" in names2 and names2[-1] == "done", "重生成 SSE 序列完整", str(names2[:4]))
    check(meta2.get("regenerate") is True and "user_message" not in meta2, "meta 标记为重生成且不带新用户消息", str(meta2))
except Exception as e:  # noqa: BLE001
    check(False, "重生成请求异常", str(e))

status, after = call("GET", f"/conversations/{cid2}/messages", token=access)
items_after = after.get("items", [])
users_after = [m for m in items_after if m["role"] == "user"]
asst_after = [m for m in items_after if m["role"] == "assistant"]
check(users_before == users_after, "用户消息逐字段未变", f"{len(users_before)} -> {len(users_after)}")
check(len(asst_before) == len(asst_after) == 2, "助手消息仍是种子开场白 + 1 条回复", f"{len(asst_before)} -> {len(asst_after)}")
check(len(asst_after) > 1 and asst_after[-1]["id"] != asst_before[-1]["id"], "最后一条回复被新 id 替换")
status, listing3 = call("GET", f"/personas/{pid}/conversations", token=access)
title2 = next((c["title"] for c in listing3.get("items", []) if c["id"] == cid2), None)
check(title2 == next((d for n, d in events if n == "meta"), {}).get("title"), "重生成不改会话标题", str(title2))

# ── 6. 只有种子开场白时拒绝重生成 ───────────────────────────
status, conv3 = call("POST", f"/personas/{pid}/conversations", {}, access, 201)
status3, body3 = call("POST", f"/conversations/{conv3['id']}/messages/regenerate", {}, access)
check(status3 == 409 and body3.get("code") == "NO_REPLY_TO_REGENERATE", "开场白不可重生成", f"status={status3} code={body3.get('code')}")

print(f"\nRESULT: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
