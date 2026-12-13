import { useState } from "react";
import { Button, Typography } from "antd";
import { useLocation, useNavigate } from "react-router-dom";
import { useMe } from "../lib/me.js";
import PersonaBriefModal from "../components/PersonaBriefModal.jsx";
import "../styles/start.css";

// 开站页：登录后还没有主页面（人格）时的落点。
export default function StartPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const me = useMe();
  const needScene = me?.scene_chosen === false;
  // 从骨架画廊「照这个风格新建」带过来的风格提示，预填到限定词弹窗（骨架仍由 AI 定）
  const styleHint = location.state?.styleHint || "";
  const [createOpen, setCreateOpen] = useState(false);

  const goBuild = ({ body, preset }) => navigate("/build", { state: { body, preset } });

  return (
    <div className="pf-start">
      <div className="pf-start-inner">
        <div className="pf-start-brand">
          <span className="pf-brand-mark">言</span>
          <span className="pf-start-brand-name">言筑</span>
        </div>

        <div className="pf-start-content">
          <section className="pf-start-copy">
            <Typography.Title level={2} className="pf-start-title">
              先描述一个你想创造的角色
            </Typography.Title>
            <p className="pf-start-lede">
              写下性格、关系和表达习惯。AI 会生成可聊天、可编辑的专属页面。
            </p>

            <div className="pf-start-actions">
              <Button
                type="primary"
                size="large"
                onClick={() => (needScene ? navigate("/scene") : setCreateOpen(true))}
              >
                {needScene ? "选择创作场景" : "开始创建"}
              </Button>
              {!needScene && (
                <Button size="large" type="text" onClick={() => navigate("/scene")}>
                  查看创作场景
                </Button>
              )}
            </div>
          </section>

          <ol className="pf-start-flow" aria-label="创建流程">
            <li>
              <strong>写下角色设定</strong>
              <span>选择性格、关系与表达方式</span>
            </li>
            <li>
              <strong>查看 AI 构建过程</strong>
              <span>检索、生成和校验步骤均可查看</span>
            </li>
            <li>
              <strong>进入专属对话</strong>
              <span>继续修改人格、外观和页面</span>
            </li>
          </ol>
        </div>
      </div>

      <PersonaBriefModal
        open={createOpen}
        mode="create"
        initial={{ tags: [], free_text: styleHint, name: "" }}
        onCancel={() => setCreateOpen(false)}
        onConfirm={goBuild}
      />
    </div>
  );
}
