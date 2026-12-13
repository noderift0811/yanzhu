import { useCallback, useEffect, useRef, useState } from "react";
import { request, streamSSE } from "../lib/api.js";

// M1：SSE 流式（fetch ReadableStream 逐 token 追加）。
// 事件序列：meta（用户消息落库 / 标题生成）→ token* → done（助手消息 + 配额）；
// error 事件表示上游失败，后端已回滚用户消息或恢复旧回复，前端同步清理占位。
export function useChat({ conversationId, onTitle }) {
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState(null);
  // 危机求助卡：只在用户本次输入命中危机表达时由后端 safety_card 事件下发，
  // 随会话切换/新一轮发送清空；不落消息数组，不进导出，避免污染历史记录。
  const [safety, setSafety] = useState(null);
  const loadSeq = useRef(0);
  const activeStream = useRef(null);
  // 回调放 ref：ChatView 传的是内联函数，进依赖会让 send 每次渲染都重建。
  const titleCb = useRef(onTitle);
  titleCb.current = onTitle;

  const load = useCallback(async (cid) => {
    if (!cid) {
      setMessages([]);
      return;
    }
    // 序号守卫：快速切换会话时，旧会话的迟到响应不得覆盖新会话
    const seq = ++loadSeq.current;
    setLoading(true);
    setError(null);
    setSafety(null);
    try {
      const data = await request(`/conversations/${cid}/messages?limit=50`);
      if (seq !== loadSeq.current) return;
      setMessages(data.items || []);
    } catch (e) {
      if (seq !== loadSeq.current) return;
      setError(e.message);
    } finally {
      if (seq === loadSeq.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    load(conversationId);
  }, [conversationId, load]);

  useEffect(() => {
    activeStream.current?.abort();
    activeStream.current = null;
    setSending(false);
    return () => {
      activeStream.current?.abort();
      activeStream.current = null;
    };
  }, [conversationId]);

  // 发送与「重新生成」共用同一套 SSE 消费：差异只在首帧动作与失败回滚。
  // tempAsstId 是流式占位气泡的临时 id，done 时被库里的真实 id 顶替。
  const consume = useCallback(async ({ path, body, tempAsstId, onMeta, signal }) => {
    let acc = "";
    let streamFailed = false;
    try {
      await streamSSE(path, {
        body,
        signal,
        onEvent: (event, data) => {
          if (event === "meta") {
            onMeta?.(data);
          } else if (event === "token") {
            acc += data.text || "";
            setMessages((prev) => prev.map((m) => (m.id === tempAsstId ? { ...m, content: acc } : m)));
          } else if (event === "safety_card") {
            setSafety({ resources: data.resources || [], summary: data.summary || "" });
          } else if (event === "done") {
            window.dispatchEvent(new Event("pf-quota-changed"));
            window.dispatchEvent(new Event("pf-memory-changed"));
            setMessages((prev) => prev.map((m) => (m.id === tempAsstId ? { ...data.assistant_message } : m)));
          } else if (event === "suggestions") {
            // 追问气泡挂到最后一条助手消息上；done 已把临时 id 换成真实 id，
            // 所以按 role 定位最后一条即可，不依赖 id。
            const questions = Array.isArray(data.questions) ? data.questions.slice(0, 3) : [];
            setMessages((prev) => {
              const idx = prev.map((m) => m.role).lastIndexOf("assistant");
              if (idx < 0) return prev;
              const next = [...prev];
              next[idx] = { ...next[idx], suggestions: questions };
              return next;
            });
          } else if (event === "error") {
            streamFailed = true;
            setError(data.message);
          }
        },
      });
    } catch (e) {
      if (e.name === "AbortError") return false;
      streamFailed = true;
      setError(e.code === "QUOTA_EXCEEDED" ? "今日对话次数已用尽，明天再聊吧" : e.message);
    }
    return streamFailed;
  }, []);

  const send = useCallback(
    async (content) => {
      const text = (content || "").trim();
      if (!text || !conversationId || sending) return;
      setSending(true);
      setError(null);
      setSafety(null);
      const tempUserId = `tmp-u-${Date.now()}`;
      const tempAsstId = `tmp-a-${Date.now()}`;
      const controller = new AbortController();
      activeStream.current = controller;
      setMessages((prev) => [
        ...prev,
        { id: tempUserId, role: "user", content: text, pending: true, created_at: new Date().toISOString() },
      ]);

      const failed = await consume({
        path: `/conversations/${conversationId}/messages/stream`,
        body: { content: text },
        tempAsstId,
        signal: controller.signal,
        onMeta: (data) => {
          setMessages((prev) => [
            ...prev.map((m) => (m.id === tempUserId ? { ...data.user_message } : m)),
            { id: tempAsstId, role: "assistant", content: "", pending: true, created_at: new Date().toISOString() },
          ]);
          // 首条用户消息把「新会话」换成首句标题，后端已落库，这里同步 Tab 文案。
          if (data.title) titleCb.current?.(data.title);
        },
      });

      if (activeStream.current !== controller) return;
      activeStream.current = null;
      // 失败清理：移除占位消息（后端 error 事件时已回滚用户消息）
      if (failed) {
        setMessages((prev) => prev.filter((m) => m.id !== tempUserId && m.id !== tempAsstId));
      }
      setSending(false);
    },
    [conversationId, sending, consume]
  );

  // 重新生成最后一条助手回复：只换助手气泡，用户消息与会话标题一律不动。
  const regenerate = useCallback(async () => {
    if (!conversationId || sending) return;
    const idx = messages.map((m) => m.role).lastIndexOf("assistant");
    if (idx < 0 || idx !== messages.length - 1) return;
    // 流式被中断时可能残留一条空助手占位，它不是一条可替换的真实回复
    if (!String(messages[idx].content || "").trim()) return;
    // 种子开场白前面没有用户消息，后端也会拒绝，这里直接不发起请求。
    if (!messages.slice(0, idx).some((m) => m.role === "user")) return;
    const oldReply = messages[idx];

    setSending(true);
    setError(null);
    const tempAsstId = `tmp-r-${Date.now()}`;
    const controller = new AbortController();
    activeStream.current = controller;
    setMessages((prev) => [
      ...prev.slice(0, idx),
      { id: tempAsstId, role: "assistant", content: "", pending: true, created_at: new Date().toISOString() },
    ]);

    const failed = await consume({
      path: `/conversations/${conversationId}/messages/regenerate`,
      body: {},
      tempAsstId,
      signal: controller.signal,
    });

    if (activeStream.current !== controller) return;
    activeStream.current = null;
    // 失败时后端已把旧回复按原 id 插回，前端同步还原，避免回复凭空消失。
    if (failed) setMessages((prev) => prev.map((m) => (m.id === tempAsstId ? oldReply : m)));
    setSending(false);
  }, [conversationId, sending, messages, consume]);

  // 流式占位（内容还空的助手消息）不参与渲染：骨架的「正在写」指示已承担该状态，
  // 否则会出现一张空白气泡 + 一个打字指示同时存在
  const visible = messages.filter((m) => m.role !== "assistant" || (m.content || "").trim().length > 0);

  return { messages: visible, loading, sending, error, safety, send, regenerate, reload: () => load(conversationId) };
}
