import { useEffect, useRef } from "react";
import { message } from "antd";

// 消息级操作（复制 / 重新生成）。
// 16 套骨架各自渲染消息，但每条消息根节点都带 data-role 且顺序与 messages 一致。
// 与其改 16 个组件透传回调，不如在聊天页容器里按 DOM 顺序挂载操作按钮：
// 骨架视觉保持原样，操作条由外壳统一提供样式与行为。
async function copyText(text) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // 非安全上下文（http 公网且非 localhost）或权限被拒时走降级
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  } catch {
    return false;
  }
}

function makeButton(label, testid, onClick) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "pf-msg-action-btn";
  btn.textContent = label;
  btn.title = label;
  btn.setAttribute("aria-label", label);
  btn.dataset.testid = testid;
  btn.addEventListener("click", async (e) => {
    e.preventDefault();
    e.stopPropagation();
    await onClick();
  });
  return btn;
}

export default function MessageActions({ containerRef, conversationId, messages, sending, disabled, onRegenerate }) {
  const regenRef = useRef(onRegenerate);
  regenRef.current = onRegenerate;
  // 只用签名做依赖：流式吐字期间 messages 引用每 token 都变，但 id 序列不变，
  // 重扫 DOM / 重挂监听会拖慢首字速度。done 换真实 id、发送态切换、会话切换都会改变签名。
  const sig = `${conversationId}|${sending}|${disabled}|${messages.map((m) => m.id).join(",")}`;

  useEffect(() => {
    const root = containerRef?.current;
    if (!root) return;
    // 先清上一轮：React 复用消息节点时，游离的按钮会留下来并指向旧内容。
    root.querySelectorAll(".pf-msg-actions").forEach((el) => el.remove());
    root.querySelectorAll(".pf-msg-anchor").forEach((el) => el.classList.remove("pf-msg-anchor"));
    const box = root.querySelector(".sk-msgs");
    if (!box || disabled || sending) return;

    const nodes = box.querySelectorAll("[data-role]");
    // 骨架结构若与消息数组不对齐，宁可不挂按钮，也不能把 A 的内容复制成 B 的。
    if (nodes.length !== messages.length) return;

    nodes.forEach((node, i) => {
      const m = messages[i];
      if (!m || !String(m.content || "").trim()) return;
      // 只给静态定位的消息节点加 relative；已是 absolute/fixed 的骨架节点不能覆盖，
      // 否则摆件会错位（操作条本身用 absolute，相对它们已有的定位祖先即可）。
      if (getComputedStyle(node).position === "static") node.classList.add("pf-msg-anchor");

      const bar = document.createElement("div");
      bar.className = "pf-msg-actions";
      bar.dataset.msgIndex = String(i);
      bar.appendChild(makeButton("复制", "pf-msg-copy", async () => {
        const ok = await copyText(m.content);
        if (ok) message.success("已复制这条消息");
        else message.error("复制失败，请手动选中文本");
      }));
      if (m.role === "assistant" && i === messages.length - 1 && typeof regenRef.current === "function") {
        bar.appendChild(makeButton("重新生成", "pf-msg-regenerate", () => regenRef.current()));
      }
      node.appendChild(bar);
    });
  }, [sig, containerRef, disabled, sending, conversationId]);

  return null;
}
