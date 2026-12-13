import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Col,
  Dropdown,
  Empty,
  Modal,
  Popconfirm,
  Row,
  Segmented,
  Skeleton,
  Space,
  Tooltip,
  Typography,
  message,
} from "antd";
import {
  BgColorsOutlined,
  CodeOutlined,
  EditOutlined,
  HistoryOutlined,
  ImportOutlined,
  MoreOutlined,
  ReloadOutlined,
  StarFilled,
  StarOutlined,
  SwapOutlined,
} from "@ant-design/icons";
import { useNavigate } from "react-router-dom";
import { request } from "../lib/api.js";
import AppHeader from "../components/AppHeader.jsx";
import NameField from "../components/NameField.jsx";
import Avatar from "../components/Avatar.jsx";
import SkeletonPicker from "../components/SkeletonPicker.jsx";
import ThemePanel from "../components/ThemePanel.jsx";
import PersonaPreview from "../components/PersonaPreview.jsx";
import PersonaBriefModal from "../components/PersonaBriefModal.jsx";
import ArchivedHistoryModal from "../components/ArchivedHistoryModal.jsx";
import ImportModal from "../components/ImportModal.jsx";
import { SKELETON_NAMES } from "../components/skeletons/index.js";

// 人格库：卡片网格 + 当前场景 / 已归档切换。归档 Tab 只读回看历史，不产生新内容。
export default function PersonasPage() {
  const navigate = useNavigate();
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [scope, setScope] = useState("active"); // active | archived
  const [activeCount, setActiveCount] = useState(0);
  const [archivedCount, setArchivedCount] = useState(0);
  const [historyTarget, setHistoryTarget] = useState(null); // 归档人格只读回看
  const [regenTarget, setRegenTarget] = useState(null); // 重新生成目标人格（统一走 /build 五步链路）
  const [pickTarget, setPickTarget] = useState(null); // 换骨架目标人格
  const [themeTarget, setThemeTarget] = useState(null); // 调配色目标人格
  const [renameTarget, setRenameTarget] = useState(null); // 改名目标人格
  const [renameValue, setRenameValue] = useState("");
  const [renaming, setRenaming] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);

  const goBuild = ({ body, preset }) => navigate("/build", { state: { body, preset } });

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      const data = await request(`/personas?scope=${scope}`);
      setItems(data.items || []);
      setActiveCount(data.active_count ?? 0);
      setArchivedCount(data.archived_count ?? 0);
    } catch (e) {
      setLoadError(e.message);
    } finally {
      setLoading(false);
    }
  }, [scope]);

  useEffect(() => {
    load();
  }, [load]);

  const remove = async (id) => {
    try {
      await request(`/personas/${id}`, { method: "DELETE" });
      message.success("已删除");
      load();
    } catch (e) {
      message.error(e.message);
    }
  };

  // 设为主页面：登录后直达这个人格。不耗配额、不调 LLM。
  const setPrimary = async (p) => {
    if (p.is_primary) return;
    try {
      await request(`/personas/${p.id}`, { method: "PATCH", body: { set_primary: true } });
      message.success(`已把「${p.name}」设为登录后的主页面`);
      load();
    } catch (e) {
      message.error(e.message);
    }
  };

  const openRename = (p) => {
    setRenameTarget(p);
    setRenameValue(p.name || "");
  };

  const runCardAction = (key, p) => {
    if (key === "rename") openRename(p);
    else if (key === "codegen") navigate(`/code-studio/${p.id}`);
    else if (key === "regen") setRegenTarget(p);
    else if (key === "delete") {
      Modal.confirm({
        title: "删除这个人格？",
        content: "关联会话和消息也会一并删除，且无法恢复。",
        okText: "删除",
        okType: "danger",
        cancelText: "取消",
        onOk: () => remove(p.id),
      });
    }
  };

  const rename = async () => {
    const next = renameValue.trim();
    if (!next) {
      message.warning("名字不能为空");
      return;
    }
    if (next === renameTarget?.name) {
      setRenameTarget(null);
      return;
    }
    setRenaming(true);
    try {
      const updated = await request(`/personas/${renameTarget.id}`, {
        method: "PATCH",
        body: { name: next },
      });
      // 后端连 spec.name 与人设提示词一起改了，这里直接用返回值覆盖，避免本地状态落后
      setItems((prev) => prev.map((x) => (x.id === updated.id ? { ...x, ...updated } : x)));
      setRenameTarget(null);
      message.success("名字已更新");
    } catch (e) {
      message.error(e.message);
    } finally {
      setRenaming(false);
    }
  };

  const archived = scope === "archived";

  return (
    <div className="pf-home">
      <AppHeader
        right={
          archived ? null : (
            <Space size={4}>
              <Button size="small" type="text" icon={<ImportOutlined />} onClick={() => setImportOpen(true)}>
                导入复刻
              </Button>
              <Button size="small" type="text" onClick={() => setCreateOpen(true)}>新建人格</Button>
            </Space>
          )
        }
      />
      <div className="pf-page">
        <div className="pf-personas-head">
          <Typography.Title level={4}>人格库</Typography.Title>
          <Segmented
            className="pf-scope-tabs"
            value={scope}
            onChange={setScope}
            options={[
              { label: `当前场景 (${activeCount})`, value: "active" },
              { label: `已归档 (${archivedCount})`, value: "archived" },
            ]}
          />
        </div>
        {loading ? (
          <Row gutter={[16, 16]} aria-label="正在加载人格">
            {Array.from({ length: 3 }, (_, i) => (
              <Col key={i} xs={24} sm={12} md={8}>
                <Card className="pf-persona-card pf-persona-skeleton">
                  <Skeleton active avatar paragraph={{ rows: 3 }} />
                </Card>
              </Col>
            ))}
          </Row>
        ) : loadError ? (
          <Alert
            type="error"
            showIcon
            message="人格列表暂时无法加载"
            description={loadError}
            action={<Button size="small" onClick={load}>重试</Button>}
          />
        ) : items.length === 0 ? (
          archived ? (
            <Empty description="还没有归档的人格。切换场景时，旧场景的人格会收进这里，随时可以翻出来回看" />
          ) : (
            <Empty description="还没有人格，去创建一个吧">
              <Button type="primary" onClick={() => setCreateOpen(true)}>
                新建人格
              </Button>
            </Empty>
          )
        ) : (
          <Row gutter={[16, 16]} align="stretch">
            {items.map((p) => (
              <Col key={p.id} xs={24} sm={12} md={8}>
                <Card
                  className="pf-persona-card"
                  /* 封面即这套骨架的实时渲染：一眼看到界面长什么样，而不是读一行字 */
                  cover={<PersonaPreview persona={p} />}
                  actions={
                    archived
                      ? [
                          <Button
                            key="history"
                            type="link"
                            size="small"
                            icon={<HistoryOutlined />}
                            onClick={() => setHistoryTarget(p)}
                          >
                            查看历史
                          </Button>,
                          <Popconfirm
                            key="del"
                            title="删除这个归档人格？"
                            description="其会话与消息将一并删除，且无法恢复"
                            okText="删除"
                            cancelText="取消"
                            onConfirm={() => remove(p.id)}
                          >
                            <Button type="link" size="small" danger>
                              删除
                            </Button>
                          </Popconfirm>,
                        ]
                      : [
                          <Button key="open" type="primary" size="small" onClick={() => navigate(`/chat/${p.id}`)}>
                            打开对话
                          </Button>,
                          <Dropdown
                            key="more"
                            trigger={["click"]}
                            menu={{
                              items: [
                                { key: "rename", label: "重命名", icon: <EditOutlined /> },
                                { key: "codegen", label: "代码工作台", icon: <CodeOutlined /> },
                                { key: "regen", label: "重新生成", icon: <ReloadOutlined /> },
                                { key: "delete", label: "删除", danger: true },
                              ],
                              onClick: ({ key }) => runCardAction(key, p),
                            }}
                          >
                            <Button type="text" size="small" icon={<MoreOutlined />} aria-label={`${p.name}的更多操作`}>
                              更多
                            </Button>
                          </Dropdown>,
                        ]
                  }
                >
                  <div className="pf-persona-head">
                    <Avatar name={p.name} theme={p.theme} size={48} avatar={p.avatar} />
                    <div className="pf-persona-meta">
                      <div className="pf-persona-name-row">
                        <Typography.Text strong>{p.name}</Typography.Text>
                        {archived ? (
                          <span className="pf-arch-badge">已归档 · 只读</span>
                        ) : (
                          <Tooltip title={p.is_primary ? "登录后直达的主页面" : "设为登录后的主页面"}>
                            <button
                              type="button"
                              className={`pf-primary-star${p.is_primary ? " is-on" : ""}`}
                              onClick={() => setPrimary(p)}
                              aria-label={p.is_primary ? "当前主页面" : "设为主页面"}
                            >
                              {p.is_primary ? <StarFilled /> : <StarOutlined />}
                            </button>
                          </Tooltip>
                        )}
                      </div>
                      {archived ? (
                        <div className="pf-persona-sub pf-arch-meta">
                          <span>来自「{p.scene_name || "自由创作"}」</span>
                          <span>归档于 {p.archived_at ? new Date(p.archived_at).toLocaleDateString("zh-CN") : "—"}</span>
                        </div>
                      ) : (
                        <div className="pf-persona-sub">
                          <button
                            type="button"
                            className="pf-skeleton-chip"
                            onClick={() => setPickTarget(p)}
                            title="点一下换一套骨架，不消耗生成次数"
                          >
                            {SKELETON_NAMES[p.skeleton_id] || p.skeleton_id}
                            <SwapOutlined className="pf-skeleton-chip-dot" />
                          </button>
                          <button
                            type="button"
                            className="pf-theme-chip"
                            onClick={() => setThemeTarget(p)}
                            title="调整配色，不消耗生成次数"
                            aria-label="调整配色"
                          >
                            <BgColorsOutlined />
                          </button>
                          {p.status === "needs_review" && <span className="pf-badge-warn">待重生成</span>}
                        </div>
                      )}
                    </div>
                  </div>
                  <Space wrap className="pf-persona-tags">
                    {(p.keywords?.tags || []).map((t) => (
                      <span key={t} className="pf-tag pf-tag-sm">
                        {t}
                      </span>
                    ))}
                  </Space>
                </Card>
              </Col>
            ))}
          </Row>
        )}
      </div>

      <PersonaBriefModal
        open={!!regenTarget}
        mode="rebuild"
        initial={{
          tags: regenTarget?.keywords?.tags || [],
          free_text: regenTarget?.keywords?.free_text || "",
          name: regenTarget?.name || "",
        }}
        rebuildTargetId={regenTarget?.id}
        rebuildName={regenTarget?.name}
        defaultTarget="overwrite"
        onCancel={() => setRegenTarget(null)}
        onConfirm={goBuild}
      />

      <Modal
        title="改个名字"
        open={!!renameTarget}
        onOk={rename}
        onCancel={() => setRenameTarget(null)}
        confirmLoading={renaming}
        okText="保存"
        okButtonProps={{ disabled: !renameValue.trim() }}
      >
        <Typography.Paragraph type="secondary">
          名字会同步写进人设提示词，聊天里的自称也会跟着变；已有会话与消息不受影响。
        </Typography.Paragraph>
        <NameField
          value={renameValue}
          label="角色名字"
          hint="2-20 字，随时可以再改"
          onChange={setRenameValue}
        />
      </Modal>

      <SkeletonPicker
        open={!!pickTarget}
        persona={pickTarget}
        onClose={() => setPickTarget(null)}
        onSwitched={(updated) => {
          setItems((prev) => prev.map((x) => (x.id === updated.id ? { ...x, ...updated } : x)));
          setPickTarget(null);
        }}
      />

      <ThemePanel
        open={!!themeTarget}
        persona={themeTarget}
        onClose={() => setThemeTarget(null)}
        onSaved={(updated) => {
          setItems((prev) => prev.map((x) => (x.id === updated.id ? { ...x, ...updated } : x)));
          setThemeTarget(null);
        }}
      />

      <PersonaBriefModal
        open={createOpen}
        mode="create"
        onCancel={() => setCreateOpen(false)}
        onConfirm={goBuild}
      />

      <ArchivedHistoryModal
        open={!!historyTarget}
        persona={historyTarget}
        onClose={() => setHistoryTarget(null)}
      />

      <ImportModal
        open={importOpen}
        onCancel={() => setImportOpen(false)}
        onDone={() => { setImportOpen(false); setScope("active"); load(); }}
      />
    </div>
  );
}
