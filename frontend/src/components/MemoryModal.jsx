import { useCallback, useEffect, useState } from "react";
import { Button, Empty, Modal, Popconfirm, Typography, message } from "antd";
import { DeleteOutlined, BulbOutlined } from "@ant-design/icons";
import { request } from "../lib/api.js";
import "../styles/memory.css";

// 「ta 记住的事」：跨会话的事实卡。用户可查看、可删除——删了立即从下一句对话的
// system_prompt 里消失，不重跑工程师模型、不耗配额。这里只读 + 删除，不提供新增，
// 新增完全由聊天时自动提取，避免把记忆做成需要手工维护的负担。
export default function MemoryModal({ open, personaId, personaName, onClose }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    if (!personaId) return;
    setLoading(true);
    try {
      const data = await request(`/personas/${personaId}/memories`);
      setItems(data.items || []);
    } catch (e) {
      message.error(e.message || "加载失败");
    } finally {
      setLoading(false);
    }
  }, [personaId]);

  useEffect(() => {
    if (open) load();
  }, [open, load]);

  const remove = async (id) => {
    try {
      await request(`/personas/${personaId}/memories/${id}`, { method: "DELETE" });
      setItems((prev) => prev.filter((m) => m.id !== id));
      window.dispatchEvent(new Event("pf-memory-changed")); // 让聊天页的生效徽章同步条数
      message.success("已忘掉这一条");
    } catch (e) {
      message.error(e.message || "删除失败");
    }
  };

  return (
    <Modal
      title={<span><BulbOutlined /> {personaName || "ta"} 记住的事</span>}
      open={open}
      onCancel={onClose}
      footer={<Button onClick={onClose}>关闭</Button>}
      width={520}
      destroyOnClose
    >
      <Typography.Paragraph type="secondary" className="pf-mem-hint">
        聊天时提到的重要背景（时间、计划、身体状况、重要的人）会被记下来，让 ta 在之后的对话里接得住。
        这些事实只存在你自己的账号里，随时可以忘掉。
      </Typography.Paragraph>
      {loading ? (
        <div className="pf-chat-loading">正在加载…</div>
      ) : items.length === 0 ? (
        <Empty description="还没有记住什么，聊几句试试" />
      ) : (
        <ul className="pf-mem-list">
          {items.map((m) => (
            <li key={m.id} className="pf-mem-item">
              <span className="pf-mem-fact">{m.fact}</span>
              <Popconfirm title="忘掉这一条？" okText="忘掉" cancelText="取消" onConfirm={() => remove(m.id)}>
                <Button type="text" size="small" danger icon={<DeleteOutlined />} aria-label="删除这条记忆" />
              </Popconfirm>
            </li>
          ))}
        </ul>
      )}
      <div className="pf-mem-foot">共 {items.length} 条 · 最多记住 10 条</div>
    </Modal>
  );
}
