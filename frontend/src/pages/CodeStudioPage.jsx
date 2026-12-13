import { useCallback, useEffect, useState } from "react";
import { Button, Empty, Input, Space, Spin, Tag, Typography, message } from "antd";
import { ArrowLeftOutlined, CheckCircleOutlined, CloseCircleOutlined, CodeOutlined, RollbackOutlined } from "@ant-design/icons";
import { useNavigate, useParams } from "react-router-dom";
import { request } from "../lib/api.js";
import AppHeader from "../components/AppHeader.jsx";
import "../styles/code-studio.css";

// 代码工作台：把 LLM 产出的界面补丁在 sandbox iframe 中预览，人工采用才写回人格。
// 关键：srcDoc 只在 sandbox="allow-scripts" 且不含 allow-same-origin 的 iframe 里运行，
// 生成内容永远进不了主文档 DOM；后端还额外做了标签/属性/URL 白名单校验。
export default function CodeStudioPage() {
  const { personaId } = useParams();
  const navigate = useNavigate();
  const [persona, setPersona] = useState(null);
  const [current, setCurrent] = useState(null);
  const [versions, setVersions] = useState([]);
  const [preview, setPreview] = useState(null);
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [adopting, setAdopting] = useState(false);
  const [instruction, setInstruction] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [detail, cur, list] = await Promise.all([
        request(`/personas/${personaId}`),
        request(`/codegen/current?persona_id=${personaId}`),
        request(`/codegen/list?persona_id=${personaId}`),
      ]);
      setPersona(detail);
      setCurrent(cur.current);
      setVersions(list.items || []);
      if (cur.current) setPreview(cur.current);
    } catch (e) {
      message.error(e.message);
    } finally {
      setLoading(false);
    }
  }, [personaId]);

  useEffect(() => { load(); }, [load]);

  const generate = async () => {
    setGenerating(true);
    try {
      const data = await request("/codegen/build", {
        method: "POST",
        body: { persona_id: personaId, request: instruction.trim() },
      });
      setPreview({
        id: data.version_id,
        title: data.patch?.title,
        summary: data.patch?.summary,
        preview_html: data.preview_html,
        status: "draft",
        model: data.model,
      });
      setReport(data.report);
      message.success(data.needs_review ? "已生成（走了确定性兜底，请复核）" : "界面补丁已生成，请预览后决定是否采用");
      const list = await request(`/codegen/list?persona_id=${personaId}`);
      setVersions(list.items || []);
    } catch (e) {
      message.error(e.message);
    } finally {
      setGenerating(false);
    }
  };

  const adopt = async () => {
    if (!preview) return;
    if (preview.status === "adopted") { message.info("当前版本已采用"); return; }
    setAdopting(true);
    try {
      await request("/codegen/adopt", {
        method: "POST",
        body: { persona_id: personaId, version_id: preview.id },
      });
      message.success("已采用：补丁已写入人格，聊天与导出不受影响");
      await load();
      const list = await request(`/codegen/list?persona_id=${personaId}`);
      setVersions(list.items || []);
      const target = list.items?.find((v) => v.id === preview.id);
      if (target) setPreview(target);
    } catch (e) {
      message.error(e.message);
    } finally {
      setAdopting(false);
    }
  };

  const rollback = async () => {
    try {
      await request("/codegen/rollback", { method: "POST", body: { persona_id: personaId } });
      message.success("已回滚到骨架装配版本");
      setPreview(null);
      setReport(null);
      await load();
    } catch (e) {
      message.error(e.message);
    }
  };

  if (loading) return <div className="cs-loading"><Spin tip="加载工作台…" /></div>;

  return (
    <div className="cs-root">
      <AppHeader />
      <main className="cs-main">
        <div className="cs-head">
          <Button type="text" icon={<ArrowLeftOutlined />} onClick={() => navigate("/personas")}>返回人格库</Button>
          <div>
            <Typography.Title level={4} className="cs-title">代码工作台 · {persona?.name || "人格"}</Typography.Title>
            <Typography.Text type="secondary">
              LLM 直接产出界面补丁 → 静态安全校验 → 沙箱预览 → 人工采用。骨架链路保持不变。
            </Typography.Text>
          </div>
          <Space>
            <Button type="primary" icon={<CodeOutlined />} loading={generating} onClick={generate}>
              {generating ? "编译中…" : "生成界面补丁"}
            </Button>
            <Button danger icon={<RollbackOutlined />} onClick={rollback} disabled={!current}>回滚到骨架</Button>
          </Space>
        </div>
        <div className="cs-instruction">
          <Typography.Text strong>局部修改意图</Typography.Text>
          <Input.TextArea
            value={instruction}
            onChange={(event) => setInstruction(event.target.value)}
            maxLength={200}
            rows={2}
            placeholder="例如：把主区域改成更宽的单栏，标题放大，整体增加淡蓝色质感"
            allowClear
          />
        </div>

        <div className="cs-grid">
          <section className="cs-panel">
            <div className="cs-panel-head">
              <Typography.Text strong>沙箱预览</Typography.Text>
              {preview?.status === "adopted" && <Tag color="green">当前采用版本</Tag>}
              {preview?.status === "draft" && <Tag color="blue">草稿 · 未采用</Tag>}
            </div>
            {preview ? (
              <>
                <div className="cs-frame-wrap">
                  <iframe
                    key={preview.id}
                    className="cs-frame"
                    title="界面补丁沙箱预览"
                    sandbox="allow-scripts"
                    srcDoc={preview.preview_html}
                  />
                </div>
                <div className="cs-preview-foot">
                  <Typography.Text type="secondary">{preview.summary}</Typography.Text>
                  <Button type="primary" onClick={adopt} loading={adopting} disabled={preview.status === "adopted"}>
                    {preview.status === "adopted" ? "已采用" : "采用此版本"}
                  </Button>
                </div>
              </>
            ) : (
              <Empty description="尚无界面补丁，点右上角「生成界面补丁」开始" className="cs-empty" />
            )}
          </section>

          <aside className="cs-side">
            <section className="cs-panel cs-report">
              <div className="cs-panel-head"><Typography.Text strong>校验报告</Typography.Text></div>
              {report ? (
                <>
                  <div className="cs-report-line">
                    {report.valid
                      ? <Tag icon={<CheckCircleOutlined />} color="green">通过</Tag>
                      : <Tag icon={<CloseCircleOutlined />} color="red">未通过</Tag>}
                    <Typography.Text type="secondary">模型 {preview?.model || "—"}</Typography.Text>
                  </div>
                  <Typography.Paragraph type="secondary" className="cs-checks">
                    检查项：{(report.checks || []).join(" · ")}
                  </Typography.Paragraph>
                  {report.violations?.length > 0 && (
                    <ul className="cs-violations">
                      {report.violations.map((v, i) => <li key={i}>{v}</li>)}
                    </ul>
                  )}
                  {report.fallback_reason && (
                    <Typography.Paragraph type="warning" className="cs-checks">
                      兜底原因：{report.fallback_reason}
                    </Typography.Paragraph>
                  )}
                </>
              ) : (
                <Typography.Text type="secondary">生成后显示：schema、危险 token、标签/属性/URL 白名单、闭合配平等检查结果。</Typography.Text>
              )}
            </section>

            <section className="cs-panel cs-history">
              <div className="cs-panel-head"><Typography.Text strong>版本历史</Typography.Text></div>
              {versions.length ? (
                <ul className="cs-versions">
                  {versions.map((v) => (
                    <li key={v.id}>
                      <button
                        type="button"
                        className={`cs-version${preview?.id === v.id ? " is-active" : ""}`}
                        onClick={() => { setPreview(v); setReport(null); }}
                      >
                        <span className="cs-version-title">{v.title}</span>
                        <span className="cs-version-time">{new Date(v.created_at).toLocaleString("zh-CN")}</span>
                        <Tag color={v.status === "adopted" ? "green" : v.status === "draft" ? "blue" : "default"}>
                          {v.status === "adopted" ? "采用" : v.status === "draft" ? "草稿" : "归档"}
                        </Tag>
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <Typography.Text type="secondary">暂无历史版本</Typography.Text>
              )}
            </section>
          </aside>
        </div>
      </main>
    </div>
  );
}
