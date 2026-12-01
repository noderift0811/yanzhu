import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Input, Modal, Space, Typography, message } from "antd";
import { DeleteOutlined, SearchOutlined } from "@ant-design/icons";
import { request } from "../lib/api.js";
import "../styles/corpus-modal.css";

// 私有语料：最多 3 份 markdown，复用 BM25-lite 检索。
// 内置 4 份场景语料仍是底线层，护栏条目命中时优先占位，私有语料盖不掉。
export default function CorpusModal({ open, onClose }) {
  const [items, setItems] = useState([]);
  const [max, setMax] = useState(3);
  const [loading, setLoading] = useState(false);
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState(null);

  const load = useCallback(async () => {
    try {
      const d = await request("/corpus");
      setItems(d.items || []);
      setMax(d.max ?? 3);
    } catch (e) {
      message.error(e.message);
    }
  }, []);

  useEffect(() => {
    if (open) {
      load();
      setHits(null);
    }
  }, [open, load]);

  const upload = async () => {
    setLoading(true);
    try {
      await request("/corpus", { method: "POST", body: { title: title.trim() || "我的语料", content } });
      setTitle("");
      setContent("");
      message.success("语料已加入检索");
      load();
    } catch (e) {
      message.error(e.message);
    } finally {
      setLoading(false);
    }
  };

  const remove = async (id) => {
    try {
      await request(`/corpus/${id}`, { method: "DELETE" });
      message.success("已删除");
      load();
    } catch (e) {
      message.error(e.message);
    }
  };

  const search = async () => {
    if (!query.trim()) return;
    try {
      const d = await request(`/corpus/search?q=${encodeURIComponent(query)}&top_k=3`);
      setHits(d.hits || []);
    } catch (e) {
      message.error(e.message);
    }
  };

  return (
    <Modal open={open} title="我的私有语料" footer={null} onCancel={onClose} width={640} destroyOnClose>
      <Typography.Paragraph type="secondary" className="pf-corpus-lead">
        写下自己的笔记、清单或偏好（markdown），最多 {max} 份。生成人格时它们会和内置语料一起被检索；
        内置的安全护栏始终保底，私有语料不会盖掉它。
      </Typography.Paragraph>

      <div className="pf-corpus-list">
        {items.length === 0 && <div className="pf-corpus-empty">还没有私有语料</div>}
        {items.map((it) => (
          <div className="pf-corpus-item" key={it.id}>
            <div>
              <strong>{it.title}</strong>
              <span className="pf-corpus-meta">{it.entry_count} 段 · {it.created_at?.slice(0, 10)}</span>
            </div>
            <Button size="small" danger type="text" icon={<DeleteOutlined />} onClick={() => remove(it.id)}>
              删除
            </Button>
          </div>
        ))}
      </div>

      {items.length < max && (
        <div className="pf-corpus-form">
          <Input
            placeholder="语料标题（例如：奶奶的照护笔记）"
            value={title}
            maxLength={40}
            onChange={(e) => setTitle(e.target.value)}
          />
          <Input.TextArea
            rows={5}
            placeholder={"## 一个小标题\n\n这里写具体内容；用 ## 分段，检索时每段是一条证据。"}
            value={content}
            onChange={(e) => setContent(e.target.value)}
          />
          <Button type="primary" onClick={upload} loading={loading} disabled={!content.trim()}>
            加入语料库
          </Button>
        </div>
      )}
      {items.length >= max && (
        <Alert type="info" showIcon message={`已存满 ${max} 份，删除一份后可再添加`} />
      )}

      <div className="pf-corpus-search">
        <Space.Compact style={{ width: "100%" }}>
          <Input
            placeholder="现场验证：输入一句话看检索命中"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onPressEnter={search}
          />
          <Button icon={<SearchOutlined />} onClick={search}>检索</Button>
        </Space.Compact>
        {hits && (
          <div className="pf-corpus-hits">
            {hits.length === 0 && <div className="pf-corpus-empty">没有命中</div>}
            {hits.map((h) => (
              <div className="pf-corpus-hit" key={h.id}>
                <span className={`pf-corpus-src is-${h.source}`}>
                  {h.source === "private" ? "私有" : "内置"}
                </span>
                <strong>{h.title}</strong>
                <span>{h.text?.slice(0, 90)}…</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </Modal>
  );
}
