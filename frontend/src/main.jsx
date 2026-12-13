import React from "react";
import ReactDOM from "react-dom/client";
import { ConfigProvider, theme } from "antd";
import zhCN from "antd/locale/zh_CN";
import { useSyncExternalStore } from "react";
import "antd/dist/reset.css";
import App from "./App.jsx";
import "./styles/theme.css";
import "./styles/mobile-safe.css"; // 移动端浮层安全区，须在浮层样式之后引入
import "./styles/skeletons.css";
import "./styles/skeletons-extra.css";
import "./styles/picker.css";
import "./styles/agent.css";
import "./styles/scene.css";

// Ant Design follows the system scheme; the 16 persona skeleton themes remain isolated.
const colorScheme = window.matchMedia("(prefers-color-scheme: dark)");
const subscribeColorScheme = (callback) => {
  colorScheme.addEventListener("change", callback);
  return () => colorScheme.removeEventListener("change", callback);
};
const getColorScheme = () => colorScheme.matches;

function AppTheme({ children }) {
  const isDark = useSyncExternalStore(subscribeColorScheme, getColorScheme, () => false);
  const appTheme = {
    algorithm: isDark ? theme.darkAlgorithm : theme.defaultAlgorithm,
    token: {
      colorPrimary: "#356c58",
      colorInfo: "#356c58",
      colorLink: "#356c58",
      colorTextBase: isDark ? "#e6eee9" : "#1d2b24",
      colorBgBase: isDark ? "#171f1b" : "#f2f5f2",
      colorBorder: isDark ? "#35443b" : "#d7e1da",
      colorBorderSecondary: isDark ? "#2a3830" : "#e4ebe6",
      borderRadius: 10,
      fontFamily:
        '-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif',
    },
    components: {
      Button: { fontWeight: 600, controlHeight: 40 },
      Card: { borderRadiusLG: 18 },
      Tabs: { itemSelectedColor: "#285543", inkBarColor: "#356c58" },
      Switch: { colorPrimary: "#356c58", colorPrimaryHover: "#285543" },
    },
  };
  return (
    <ConfigProvider locale={zhCN} theme={appTheme}>
      {children}
    </ConfigProvider>
  );
}

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <AppTheme>
      <App />
    </AppTheme>
  </React.StrictMode>
);
