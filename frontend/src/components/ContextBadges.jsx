import { useEffect, useState } from "react";
import { request } from "../lib/api.js";
import "../styles/context-badges.css";

// 本轮生效上下文徽章：把「零配额即时定制真正生效了」变成看得见的东西。
// 只展示有明确数据来源的两类：账号语气（me.tone）与该人格记住的事实数（/memories）。
// 宠物心情已在悬浮角直接可见，不重复占头部空间。
const TONE_LABELS = {
  calm: "语气更沉稳",
  brief: "回复更简短",
  no_exclaim: "不用感叹号",
};

export default function ContextBadges({ personaId, tone }) {
  const [memoryCount, setMemoryCount] = useState(0);

  useEffect(() => {
    if (!personaId) { setMemoryCount(0); return; }
    let live = true;
    const load = () => request(`/personas/${personaId}/memories`)
      .then((data) => { if (live) setMemoryCount(data.count || 0); })
      .catch(() => { if (live) setMemoryCount(0); });
    load();
    // 删除记忆卡后同步条数；发新消息记下新事也走这个事件（由 useChat 在 done 时派发）。
    window.addEventListener("pf-memory-changed", load);
    return () => { live = false; window.removeEventListener("pf-memory-changed", load); };
  }, [personaId]);

  const tones = Object.keys(TONE_LABELS).filter((k) => tone?.[k]);
  if (!tones.length && !memoryCount) return null;

  return (
    <div className="pf-ctx-badges" aria-label="本轮生效的定制上下文">
      <span className="pf-ctx-label">本轮生效</span>
      {tones.map((k) => (
        <span key={k} className="pf-ctx-badge pf-ctx-tone">{TONE_LABELS[k]}</span>
      ))}
      {memoryCount > 0 && (
        <span className="pf-ctx-badge pf-ctx-memory" title="ta 记住的关于你的事">记住 {memoryCount} 件事</span>
      )}
    </div>
  );
}
