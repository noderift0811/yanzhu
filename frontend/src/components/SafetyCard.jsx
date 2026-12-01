import { createPortal } from "react-dom";
import { useEffect, useState } from "react";
import { HeartOutlined } from "@ant-design/icons";
import "../styles/safety-card.css";

// 危机求助卡：后端在用户输入命中危机表达时随 SSE 下发 safety_card 事件，
// 这里用 Portal 挂到骨架消息容器末尾（与 FollowUpBubbles 同款做法），
// 不进消息数组、不被 16 套骨架渲染、不进导出——它是一次性资源提示，不是聊天内容。
//
// 视觉刻意走纸感外壳 token 而非骨架 --pf-*：深色骨架下也必须清晰可读，
// 生命安全信息不能因换风格而看不清。
export default function SafetyCard({ container, data }) {
  const [target, setTarget] = useState(null);

  useEffect(() => {
    if (!data || !container?.current) { setTarget(null); return; }
    setTarget(container.current.querySelector(".sk-msgs"));
  }, [data, container]);

  if (!target || !data) return null;
  const resources = Array.isArray(data.resources) ? data.resources : [];

  return createPortal(
    <div className="pf-safety-card" role="alert" aria-label="心理援助资源">
      <div className="pf-safety-head">
        <HeartOutlined />
        <span>有句话想先告诉你</span>
      </div>
      <p className="pf-safety-lead">
        你现在的感受很重要。如果难受得撑不住，下面这些地方有人愿意听你说——不用一个人扛。
      </p>
      <ul className="pf-safety-resources">
        {resources.map((r, i) => <li key={i}>{r}</li>)}
      </ul>
      {data.summary ? <div className="pf-safety-foot">{data.summary}</div> : null}
    </div>,
    target
  );
}
