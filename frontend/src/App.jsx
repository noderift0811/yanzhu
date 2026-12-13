import { lazy, Suspense, useEffect, useState } from "react";
import { HashRouter, Navigate, Route, Routes } from "react-router-dom";
import { Spin } from "antd";
import { bootstrapAuth } from "./lib/api.js";
import { loadMe, getMe, useMe } from "./lib/me.js";
import LoginPage from "./pages/LoginPage.jsx";
import AssistantFab from "./components/AssistantFab.jsx";

// 路由级代码分割：登录页为首屏保持直载，其余页面按需加载。
// 专属网站模式：新建/重建都走「弹窗输入 → /build 五步施工」，首页三态向导已拆掉。
const PersonasPage = lazy(() => import("./pages/PersonasPage.jsx"));
const ChatPage = lazy(() => import("./pages/ChatPage.jsx"));
const BuildPage = lazy(() => import("./pages/BuildPage.jsx"));
const ScenePage = lazy(() => import("./pages/ScenePage.jsx"));
const StartPage = lazy(() => import("./pages/StartPage.jsx"));
// 骨架画廊：纯 mock 数据、不请求后端，用于随时比对 16 套骨架
const SkeletonGalleryPage = lazy(() => import("./pages/SkeletonGalleryPage.jsx"));
const CodeStudioPage = lazy(() => import("./pages/CodeStudioPage.jsx"));

function Boot() {
  return (
    <div className="pf-boot">
      <Spin size="large" tip="正在恢复会话…">
        <div className="pf-boot-ph" />
      </Spin>
    </div>
  );
}

// 专属网站模式的登录落点：只做一次分流，不渲染任何外壳。
// 有主页面 → 直接进 /chat/:id；还没建过人格 → /start 开站页；没选场景 → /scene。
function Landing() {
  const [state, setState] = useState({ ready: false, me: null });

  useEffect(() => {
    let live = true;
    bootstrapAuth()
      .then(async (ok) => {
        if (!ok) {
          if (live) setState({ ready: true, me: null });
          return;
        }
        try {
          const me = await loadMe(true);
          if (live) setState({ ready: true, me });
        } catch {
          if (live) setState({ ready: true, me: null });
        }
      })
      .catch(() => live && setState({ ready: true, me: null }));
    return () => {
      live = false;
    };
  }, []);

  if (!state.ready) return <Boot />;
  if (!state.me) return <Navigate to="/login" replace />;
  if (state.me.scene_chosen === false) return <Navigate to="/scene" replace />;
  if (state.me.primary_persona_id) {
    return <Navigate to={`/chat/${state.me.primary_persona_id}`} replace />;
  }
  return <Navigate to="/start" replace />;
}

// allowNoScene：只有 /scene 自己要用，否则「还没选场景」会被自己无限重定向
function Guard({ children, allowNoScene = false }) {
  // 站内跳转时 me 已在缓存里：直接放行、后台静默刷新；只有硬刷新（缓存为空）才等 Boot。
  // 之前每次路由挂载都 loadMe(true) 并挡一层「正在恢复会话」，从五步施工跳到专属页面
  // 会闪一次全屏白加载——而那一刀恰好是「交付」的时刻，最不该看起来像在恢复会话。
  const cached = getMe();
  const [state, setState] = useState({ ready: !!cached, ok: !!cached });
  const me = useMe();

  useEffect(() => {
    let live = true;
    bootstrapAuth()
      .then(async (ok) => {
        if (!ok) return live && setState({ ready: true, ok: false });
        try {
          await loadMe(true);
        } catch {
          /* 401 已由 request 统一处理并跳登录 */
        }
        if (live) setState({ ready: true, ok: true });
      })
      .catch(() => live && setState({ ready: true, ok: false }));
    return () => {
      live = false;
    };
  }, []);

  if (!state.ready) return <Boot />;
  if (!state.ok) return <Navigate to="/login" replace />;
  // 场景是账号级的唯一入口：没选过就先选，其余页面一律进不来
  if (!allowNoScene && me && me.scene_chosen === false) return <Navigate to="/scene" replace />;
  return (
    <>
      {children}
      {/* 选场景页不需要调参台：那里没有当前场景可调，悬浮球只会挡视线 */}
      {!allowNoScene && <AssistantFab />}
    </>
  );
}

export default function App() {
  // antd 主题统一在 main.jsx 的 ConfigProvider（纸感 --yz-* 同源）；
  // 这里原来还有一层 colorPrimary 靛蓝的旧 Provider，会把外壳又刷回默认蓝，已删。
  return (
    <HashRouter>
        <Suspense fallback={<Boot />}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/gallery" element={<SkeletonGalleryPage />} />
            <Route path="/scene" element={<Guard allowNoScene><ScenePage /></Guard>} />
            <Route path="/start" element={<Guard><StartPage /></Guard>} />
            <Route path="/build" element={<Guard><BuildPage /></Guard>} />
            <Route path="/" element={<Landing />} />
            <Route path="/personas" element={<Guard><PersonasPage /></Guard>} />
            <Route path="/chat/:id" element={<Guard><ChatPage /></Guard>} />
            <Route path="/code-studio/:personaId" element={<Guard><CodeStudioPage /></Guard>} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
      </HashRouter>
  );
}
