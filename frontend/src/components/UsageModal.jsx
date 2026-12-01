import { useEffect, useState } from "react";
import { Modal, Typography } from "antd";
import { fetchUsage } from "../lib/me.js";
import "../styles/usage-modal.css";

const LABELS = {
  engineer: "生成人格",
  persona: "对话回复",
  suggest: "追问建议",
  decorate: "AI 装修",
};

// 近 7 天调用统计：llm_calls 按用户自然日聚合，失败也计入（标红）。
export default function UsageModal({ open, onClose }) {
  const [days, setDays] = useState([]);
  const [total, setTotal] = useState(0);

  useEffect(() => {
    if (!open) return;
    fetchUsage()
      .then((d) => { setDays(d.days || []); setTotal(d.total || 0); })
      .catch(() => { setDays([]); setTotal(0); });
  }, [open]);

  const max = Math.max(1, ...days.map((d) => Object.values(d.purposes || {}).reduce((s, v) => s + v.ok + v.error, 0)));
  const today = days.length ? days[days.length - 1].date : "";

  return (
    <Modal open={open} title="近 7 天用量" footer={null} onCancel={onClose} width={520} destroyOnClose>
      <Typography.Paragraph type="secondary" className="pf-usage-lead">
        按你设备的本地日期统计，共 {total} 次模型调用（含失败）。配额每天自动重置，这里看的是趋势。
      </Typography.Paragraph>
      <div className="pf-usage-chart">
        {days.map((d) => {
          const parts = Object.entries(d.purposes || {});
          const sum = parts.reduce((s, [, v]) => s + v.ok + v.error, 0);
          return (
            <div className="pf-usage-col" key={d.date}>
              <div className="pf-usage-bar-wrap" title={`${d.date} · ${sum} 次`}>
                {sum === 0 && <span className="pf-usage-empty" />}
                {parts.map(([purpose, v]) => (
                  <span
                    key={purpose}
                    className={`pf-usage-seg pf-usage-${purpose}`}
                    style={{ height: `${Math.max(3, (v.ok + v.error) / max * 100)}%` }}
                    title={`${LABELS[purpose] || purpose}：${v.ok} 成功 / ${v.error} 失败`}
                  />
                ))}
              </div>
              <span className={`pf-usage-date${d.date === today ? " is-today" : ""}`}>
                {d.date?.slice(5)}
              </span>
            </div>
          );
        })}
      </div>
      <div className="pf-usage-legend">
        {Object.entries(LABELS).map(([k, v]) => (
          <span key={k}><i className={`pf-usage-${k}`} />{v}</span>
        ))}
        <span className="pf-usage-note">失败调用在悬浮提示里单列</span>
      </div>
    </Modal>
  );
}
