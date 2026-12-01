import { useEffect, useState } from "react";
import { Button, Empty, List, Modal, Space, Typography, message } from "antd";
import { DownloadOutlined, HistoryOutlined } from "@ant-design/icons";
import { request } from "../lib/api.js";
import {
  buildConversationJson,
  buildConversationMarkdown,
  buildConversationText,
  conversationFileBase,
  downloadText,
} from "../lib/exportChat.js";

const FORMATS = [
  { key: "md", label: "Markdown" },
  { key: "txt", label: "纯文本" },
  { key: "json", label: "JSON" },
];

function fmt(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso || "";
  return d.toLocaleString("zh-CN", {
    hour12: false, month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
  });
}

// 归档人格的只读回看：会话列表 + 历史消息 + 导出。
// 刻意不做「继续对话」入口——后端已把归档人格的写操作挡在 409，
// 前端再放一个能点的输入框只会制造一次必然失败的请求。
export default function ArchivedHistoryModal({ open, persona, onClose }) {
  const [detail, setDetail] = useState(null);
  const [convs, setConvs] = useState([]);
  const [cid, setCid] = useState(null);
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!open || !persona?.id) return undefined;
    let live = true;
    (async () => {
      setLoading(true);
      setMessages([]);
      try {
        // 详情带上 spec：导出 Markdown / JSON 时能补全页面标题与系统提示词
        const [convData, personaDetail] = await Promise.all([
          request(`/personas/${persona.id}/conversations`),
          request(`/personas/${persona.id}`),
        ]);
        if (!live) return;
        setDetail(personaDetail);
        const items = convData.items || [];
        setConvs(items);
        setCid(items[0]?.id || null);
      } catch (e) {
        if (live) message.error(e.message);
      } finally {
        if (live) setLoading(false);
      }
    })();
    return () => { live = false; };
  }, [open, persona?.id]);

  useEffect(() => {
    if (!open || !cid) {
      setMessages([]);
      return undefined;
    }
    let live = true;
    (async () => {
      try {
        const data = await request(`/conversations/${cid}/messages?limit=100`);
        if (live) setMessages(data.items || []);
      } catch (e) {
        if (live) message.error(e.message);
      }
    })();
    return () => { live = false; };
  }, [open, cid]);

  const conversation = convs.find((c) => c.id === cid) || null;
  const exportAs = (kind) => {
    if (!messages.length) {
      message.warning("这个会话没有可导出的内容");
      return;
    }
    const exportedAt = new Date();
    const base = conversationFileBase(detail || persona, conversation, exportedAt);
    const payload = { persona: detail || persona, conversation, messages, exportedAt };
    try {
      if (kind === "md") {
        downloadText(`${base}.md`, buildConversationMarkdown(payload), "text/markdown;charset=utf-8");
      } else if (kind === "txt") {
        downloadText(`${base}.txt`, buildConversationText(payload));
      } else {
        downloadText(`${base}.json`, buildConversationJson(payload), "application/json;charset=utf-8");
      }
      message.success("已保存到浏览器的下载目录");
    } catch (e) {
      message.error(`导出失败：${e.message}`);
    }
  };

  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={null}
      width={880}
      title={<span><HistoryOutlined /> 回看「{persona?.name || "历史人格"}」</span>}
      className="pf-arch-modal"
    >
      <Typography.Paragraph type="secondary" className="pf-arch-note">
        切换场景时收进来的旧页面，只回看、不继续对话。消息与页面配置都还在，可导出留档。
      </Typography.Paragraph>
      <div className="pf-arch-body">
        <div className="pf-arch-convs">
          <div className="pf-arch-col-title">历史会话（{convs.length}）</div>
          {convs.length ? (
            <List
              size="small"
              dataSource={convs}
              renderItem={(c) => (
                <List.Item
                  className={`pf-arch-conv${c.id === cid ? " is-active" : ""}`}
                  onClick={() => setCid(c.id)}
                >
                  <span title={c.title}>{c.title}</span>
                </List.Item>
              )}
            />
          ) : (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有历史会话" />
          )}
        </div>
        <div className="pf-arch-msgs">
          {loading ? (
            <div className="pf-chat-loading">正在读取…</div>
          ) : messages.length ? (
            messages.map((m) => (
              <div key={m.id} className={`pf-arch-msg pf-arch-msg-${m.role}`}>
                <div className="pf-arch-msg-head">
                  <span className="pf-arch-msg-role">
                    {m.role === "assistant" ? (persona?.name || "伙伴") : "我"}
                  </span>
                  <span className="pf-arch-msg-time">{fmt(m.created_at)}</span>
                </div>
                <div className="pf-arch-msg-text">{m.content}</div>
              </div>
            ))
          ) : (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="选中左侧会话查看内容" />
          )}
        </div>
      </div>
      <div className="pf-arch-footer">
        <Space wrap>
          <span className="pf-arch-col-title">导出当前会话</span>
          {FORMATS.map((f) => (
            <Button
              key={f.key}
              size="small"
              icon={<DownloadOutlined />}
              disabled={!messages.length}
              onClick={() => exportAs(f.key)}
            >
              {f.label}
            </Button>
          ))}
        </Space>
      </div>
    </Modal>
  );
}
