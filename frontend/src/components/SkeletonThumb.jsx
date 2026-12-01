import { getSkeleton } from "./skeletons/index.js";
import { useThemeVars } from "../hooks/useThemeVars.js";
import "../styles/skeleton-thumb.css";

// 骨架缩略图：直接渲染骨架本体 + 这套骨架的默认主题 token，零截图零图片。
// 与 PersonaPreview 同机制但舞台更小（0.3 缩放、2 条短消息），16 套同时铺开也不卡。
// 纯展示：pointer-events 全关、aria-hidden，不抢卡片的点击选中。
const THUMB_MESSAGES = [
  { id: "th-a", role: "assistant", content: "先坐吧，慢慢说。" },
  { id: "th-u", role: "user", content: "今天有点累。" },
];

export default function SkeletonThumb({ skeletonId, theme, name }) {
  const Skeleton = getSkeleton(skeletonId);
  const persona = {
    id: "thumb",
    name: name || "预览",
    skeleton_id: skeletonId,
    spec: { skeleton_id: skeletonId, theme: theme || {}, page_copy: {} },
  };
  const { style, className } = useThemeVars(theme);

  return (
    <span className="sk-thumb" aria-hidden="true">
      <span className={`sk-thumb-stage ${className}`} style={style}>
        <Skeleton persona={persona} messages={THUMB_MESSAGES} sending={false} error="" onSend={() => {}} />
      </span>
    </span>
  );
}
