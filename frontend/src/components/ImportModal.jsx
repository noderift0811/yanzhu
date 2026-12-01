import { useRef, useState } from "react";
import { Alert, Button, Modal, Space, Typography, Upload, message } from "antd";
import { InboxOutlined } from "@ant-design/icons";
import { request } from "../lib/api.js";
import { SKELETON_NAMES } from "./skeletons/index.js";
import "../styles/import-modal.css";

const { Dragger } = Upload;

// 导入复刻：读朋友发的导出 HTML（或 spec JSON），后端白名单过滤隐私后落库。
// 两步走：先 preview 看清会带走什么，再 replicate；不调 LLM、不耗生成配额。
export default function ImportModal({ open, onCancel, onDone }) {
  const [raw, setRaw] = useState("");
  const [fileName, setFileName] = useState("");
  const [preview, setPreview] = useState(null);
  const [loading, setLoading] = useState(false);
  const inputRef = useRef(null);

  const reset = () => {
    setRaw("");
    setFileName("");
    setPreview(null);
  };

  const readFile = (file) => {
    const reader = new FileReader();
    reader.onload = () => {
      setRaw(String(reader.result || ""));
      setFileName(file.name);
      setPreview(null);
    };
    reader.onerror = () => message.error("文件读取失败");
    reader.readAsText(file);
    return false; // 阻止 Upload 自己发请求
  };

  const doPreview = async () => {
    if (!raw.trim()) {
      message.warning("请先选择文件或粘贴 spec 内容");
      return;
    }
    setLoading(true);
    try {
      const data = await request("/imports/preview", { method: "POST", body: { raw } });
      setPreview(data);
    } catch (e) {
      message.error(e.message);
    } finally {
      setLoading(false);
    }
  };

  const doReplicate = async () => {
    setLoading(true);
    try {
      const data = await request("/imports/replicate", { method: "POST", body: { raw } });
      message.success(`已复刻「${data.name}」，骨架与配色一并带过来了`);
      reset();
      onDone?.(data);
    } catch (e) {
      message.error(e.message);
    } finally {
      setLoading(false);
    }
  };

  const spec = preview?.spec;
  const report = preview?.report;

  return (
    <Modal
      open={open}
      title="导入复刻 · 从一份页面开始"
      okText="复刻为我的新人格"
      cancelText="取消"
      confirmLoading={loading}
      okButtonProps={{ disabled: !preview }}
      onOk={doReplicate}
      onCancel={() => { reset(); onCancel?.(); }}
      width={620}
      destroyOnClose
    >
      <Typography.Paragraph type="secondary" className="pf-import-lead">
        朋友把搭好的页面导出成 HTML 发给你，选进来就能复刻骨架、配色与人设。
        头像图片、摆件、便签等私人字段会被过滤，手机号/邮箱自动脱敏；安全边界按你当前的场景重新注入。
      </Typography.Paragraph>

      <Dragger accept=".html,.htm,.json" beforeUpload={readFile} showUploadList={false} maxCount={1}>
        <p className="ant-upload-drag-icon"><InboxOutlined /></p>
        <p className="ant-upload-text">{fileName || "点击或拖入导出的 .html / .json"}</p>
        <p className="ant-upload-hint">也可以直接把 JSON 内容粘到下面的输入框</p>
      </Dragger>

      <textarea
        className="pf-import-raw"
        rows={3}
        placeholder="粘贴 #yanzhu-spec 的 JSON 内容…"
        value={raw}
        onChange={(e) => { setRaw(e.target.value); setPreview(null); }}
      />

      <Space className="pf-import-actions">
        <Button onClick={doPreview} loading={loading} disabled={!raw.trim()}>
          先看看会复刻什么
        </Button>
        <button className="pf-import-reset" type="button" onClick={reset}>清空</button>
      </Space>

      {spec && (
        <div className="pf-import-preview">
          <div className="pf-import-preview-top">
            <span className="pf-import-chip" style={{ background: spec.theme?.primary }} />
            <strong>{spec.name}</strong>
            <span className="pf-import-skeleton">{SKELETON_NAMES[spec.skeleton_id] || spec.skeleton_id}</span>
          </div>
          <div className="pf-import-swatch">
            {["primary", "bg", "surface", "text", "accent"].map((k) => (
              <span key={k} style={{ background: spec.theme?.[k] }} title={k} />
            ))}
          </div>
          <div className="pf-import-prompt">{spec.system_prompt?.slice(0, 120)}…</div>
          {report?.pii_redacted?.length > 0 && (
            <Alert
              type="warning"
              showIcon
              message={`已脱敏 ${report.pii_redacted.join("、")} 等隐私信息`}
            />
          )}
          <Alert
            type="info"
            showIcon
            message={`已过滤私人字段：${(report?.dropped_fields || []).join("、") || "无"}`}
            description={`安全边界已按当前场景「${report?.safety_reinjected_for_scene || ""}」重新注入`}
          />
        </div>
      )}
    </Modal>
  );
}
