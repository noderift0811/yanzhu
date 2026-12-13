import { useEffect, useRef, useState } from "react";
import { Button, Input, Typography, message } from "antd";
import {
  RobotOutlined, SendOutlined, CheckOutlined, ReloadOutlined,
  ThunderboltOutlined, LoadingOutlined,
} from "@ant-design/icons";
import { request } from "../lib/api.js";
import { useThemeVars } from "../hooks/useThemeVars.js";
import { readableOn } from "../lib/theme.js";
import { StickerGlyph } from "./DecorationLayer.jsx";
import "../styles/ai-decorator.css";

// 快捷需求胶囊：点一下直接填进输入框并发送，降低「不知道怎么说」的门槛。
// 文案用大白话，与后端 decorate 的关键词兜底表呼应。
const QUICK = [
  "深夜咖啡馆的暖色调",
  "清爽冷调、极简一点",
  "暖纸书卷、温柔些",
  "在页面上放一朵小花",
];

// 思考态文案：只对应「真实发生的阶段」，不用定时器假推进。
// /decorate 是一次性返回，无法知道模型内部每一步何时完成；与其编造 700ms 一条的
// 假进度（模型快时跟不上、慢时停在最后一步干等），不如如实呈现三个可观测阶段：
// 请求发出 → 等模型返回（耗时不定，用加载动画表达）→ 本地校验并铺成预览。
const THINK_STEPS = [
  "读懂你的描述与意图",
  "正在生成配色与摆件方案",
  "校验对比度并铺成预览",
];

// 结果卡内嵌的迷你预览：让用户在「采用」前就能看到配色与摆件套到页面上的样子。
// 关键：预览要展示「这次改了什么」。只改摆件、配色没动时，不该甩一排色带让人误以为换了配色；
// 反过来加了花/星星就得在预览里真看到，否则标题说「添一朵花」而卡片里空空如也。
const THEME_KEYS = ["primary", "accent", "bg", "surface", "text", "font_style", "decoration"];
function themeChanged(a, b) {
  return THEME_KEYS.some((k) => (a?.[k] || "") !== (b?.[k] || ""));
}

function ResultPreview({ theme, decorations = [], baseTheme }) {
  const { style, className } = useThemeVars(theme);
  const onPrimary = readableOn(theme.primary);
  const changed = themeChanged(theme, baseTheme);
  const decos = decorations.filter((d) => d && d.type === "sticker");
  return (
    <div className={`ai-dec-preview ${className}`} style={style}>
      <div className="ai-dec-prev-bar">
        <i style={{ background: theme.primary }} />
        <span style={{ color: theme.text }}>效果预览</span>
      </div>
      <div className="ai-dec-prev-stage">
        <div className="ai-dec-prev-body">
          <p className="ai-dec-prev-a" style={{ background: theme.surface, color: theme.text }}>你来得正好，坐吧。</p>
          <p className="ai-dec-prev-u" style={{ background: theme.primary, color: onPrimary }}>今天有点累。</p>
        </div>
        {/* 摆件按真实坐标缩放画进预览：所见即所得，不用靠想象 */}
        {decos.map((d) => (
          <span
            key={d.id}
            className="ai-dec-prev-deco"
            style={{ left: `${d.x}%`, top: `${d.y}%` }}
            title="新放的摆件"
          >
            <StickerGlyph glyph={d.glyph || "flower"} size={20} />
          </span>
        ))}
      </div>
      {changed ? (
        <div className="ai-dec-prev-swatches">
          {["primary", "accent", "bg", "surface", "text"].map((k) => (
            <i key={k} style={{ background: theme[k] }} title={k} />
          ))}
        </div>
      ) : (
        <div className="ai-dec-prev-unchanged">配色保持原样{decos.length ? "，只添了摆件" : ""}</div>
      )}
    </div>
  );
}

// AI 装修师：悬浮球装修台里的第一屏。输入自然语言 → AI 产出主题 → 实时预览 → 采用落库。
// deco 是聊天页通过 decoration store 登记的 handle（含 persona 与预览/保存通道）。
export default function AiDecorator({ deco }) {
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null); // { theme, note, model, mock, decorations }
  const [baseTheme, setBaseTheme] = useState(null); // 请求前的主题，用于判断这次到底改没改配色
  const [thinkStep, setThinkStep] = useState(-1); // 当前思考步骤下标，-1 表示不在思考
  const inputRef = useRef(null);

  // 抽屉关闭/组件卸载时，若还有未采用的预览，撤销掉，避免草稿主题残留。
  useEffect(() => () => {
    deco?.resetPreview?.();
  }, [deco]);

  const submit = async (text) => {
    const want = (text ?? input).trim();
    if (!want || !deco?.persona) return;
    setLoading(true);
    setResult(null);
    // 真实阶段驱动：0=请求已发出（等模型，耗时不定），不定时推进、不编造进度。
    setThinkStep(0);
    try {
      const persona = deco.persona;
      const theme = persona?.spec?.theme || persona?.theme;
      setBaseTheme(theme);
      const data = await request("/decorate", {
        method: "POST",
        body: {
          request: want,
          theme,
          skeleton_id: persona?.skeleton_id || null,
          decorations: persona?.spec?.decorations || [],
        },
      });
      // 模型已返回：进入真实的「校验 + 铺预览」阶段，同步完成，随即收起思考态。
      setThinkStep(THINK_STEPS.length - 1);
      setResult(data);
      setInput("");
      // 立刻实时套到当前页面；用户没点「采用」前不做任何持久化。
      // 摆件（如"放朵花"）也一样先预览，采用才写库。
      deco.previewTheme?.(data.theme);
      deco.previewDecorations?.(data.decorations || []);
    } catch (e) {
      message.error(e.message || "AI 装修失败，请重试");
    } finally {
      setThinkStep(-1);
      setLoading(false);
    }
  };

  const apply = async () => {
    if (!result || !deco) return;
    setLoading(true);
    try {
      if (deco.applyDecor) {
        await deco.applyDecor(result.theme, result.decorations || []);
      } else {
        await deco.applyTheme(result.theme);
      }
      const n = (result.decorations || []).length;
      message.success(n ? `已采用，配色与 ${n} 个摆件已保存` : "已采用，新配色已保存");
      setResult(null);
    } catch (e) {
      message.error(e.message || "保存失败");
    } finally {
      setLoading(false);
    }
  };

  const retry = () => {
    deco.resetPreview?.();
    setResult(null);
    inputRef.current?.focus();
  };

  if (!deco?.persona) {
    return (
      <div className="ai-dec-hero ai-dec-hero-off">
        <div className="ai-dec-hero-icon"><RobotOutlined /></div>
        <div>
          <div className="ai-dec-hero-title">AI 装修师</div>
          <Typography.Paragraph type="secondary" className="ai-dec-hero-desc">
            进入某个专属页面后，用一句话告诉 AI 你想要的风格，它就地帮你改。现在先去人格库挑一个。
          </Typography.Paragraph>
        </div>
      </div>
    );
  }

  return (
    <div className="ai-dec-wrap">
      <div className="ai-dec-hero">
        <div className="ai-dec-hero-icon"><RobotOutlined /></div>
        <div className="ai-dec-hero-text">
          <div className="ai-dec-hero-title">
            告诉 AI 你想要什么样的页面
            <span className="ai-dec-badge">实时生效</span>
          </div>
          <Typography.Paragraph type="secondary" className="ai-dec-hero-desc">
            用大白话描述风格，或直接说"放朵花""贴个星星"——AI 当场改好配色、把元素放到页面上，满意再点采用。不改人设与聊天记录，不消耗生成次数。
          </Typography.Paragraph>
        </div>
      </div>

      <div className="ai-dec-block-label">试试这些，或自己写一句</div>
      <div className="ai-dec-quick">
        {QUICK.map((q) => (
          <button
            key={q}
            type="button"
            className="ai-dec-chip"
            disabled={loading}
            onClick={() => submit(q)}
          >
            <ThunderboltOutlined /> {q}
          </button>
        ))}
      </div>

      <div className="ai-dec-input-row">
        <Input
          ref={inputRef}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onPressEnter={() => submit()}
          placeholder="例：像深夜电台那样暖暖的…"
          maxLength={200}
          disabled={loading}
          aria-label="描述你想要的界面风格"
        />
        <Button
          type="primary"
          icon={loading ? <LoadingOutlined /> : <SendOutlined />}
          onClick={() => submit()}
          disabled={loading || !input.trim()}
          aria-label="让 AI 装修"
        />
      </div>

      {loading && thinkStep >= 0 && (
        <div className="ai-dec-thinking" aria-live="polite">
          <div className="ai-dec-thinking-head">
            <LoadingOutlined /> AI 正在思考…
          </div>
          <ol className="ai-dec-thinking-steps">
            {THINK_STEPS.map((step, i) => (
              <li
                key={step}
                className={i < thinkStep ? "done" : i === thinkStep ? "active" : ""}
              >
                <span className="ai-dec-step-dot">
                  {i < thinkStep ? <CheckOutlined /> : i + 1}
                </span>
                {step}
                {i === thinkStep && <span className="ai-dec-step-dots"><i /><i /><i /></span>}
              </li>
            ))}
          </ol>
        </div>
      )}

      {result && (
        <div className="ai-dec-result">
          <div className="ai-dec-result-head">
            <RobotOutlined /> AI 说：{result.note}
          </div>
          {(result.decorations || []).length > 0 && (
            <div className="ai-dec-deco-note">
              已往页面放了 {result.decorations.length} 个摆件（小花/星星等），可在页面上直接拖动
            </div>
          )}
          <ResultPreview theme={result.theme} decorations={result.decorations} baseTheme={baseTheme} />
          <div className="ai-dec-result-foot">
            <Button size="small" onClick={retry} icon={<ReloadOutlined />} disabled={loading}>
              重来
            </Button>
            <Button size="small" type="primary" onClick={apply} icon={<CheckOutlined />} loading={loading}>
              采用这套
            </Button>
          </div>
          <div className="ai-dec-result-meta">
            {result.mock ? "演示模式配色" : `AI · ${result.model}`}
            {" · 未保存前只是预览"}
          </div>
        </div>
      )}
    </div>
  );
}
