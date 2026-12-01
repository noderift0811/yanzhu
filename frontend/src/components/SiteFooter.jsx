import { CopyOutlined, LinkOutlined } from "@ant-design/icons";
import { Button, message, Typography } from "antd";
import "../styles/site-footer.css";

// 专属网站的页脚：言筑平台信息从顶部退到末尾，让顶部只属于用户搭出来的页面。
// 纸感 token（--yz-*）而非骨架主题——它是平台落款，不该跟着 AI 生成的皮肤变色。
//
// 不做静态二维码：在线地址靠临时隧道，域名每次重建都变，导出 HTML 或截图里的
// QR 会变成死链。降级为「复制本站链接」——用户当场复制、当场分享，永远是活链。
export default function SiteFooter() {
  const siteUrl = `${window.location.origin}${window.location.pathname}`;

  const copyLink = async () => {
    try {
      await navigator.clipboard.writeText(siteUrl);
      message.success("本站链接已复制，发给朋友即可打开");
    } catch {
      // http 环境 / 无剪贴板权限时退回到 execCommand，仍然可用
      const ta = document.createElement("textarea");
      ta.value = siteUrl;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      const done = document.execCommand("copy");
      document.body.removeChild(ta);
      message[done ? "success" : "error"](done ? "本站链接已复制" : "复制失败，请手动复制地址栏链接");
    }
  };

  return (
    <footer className="pf-site-footer">
      <div className="pf-site-footer-inner">
        <div className="pf-site-footer-brand">
          <span className="pf-brand-mark">言</span>
          <div className="pf-site-footer-copy">
            <div className="pf-site-footer-name">言筑 <em>YanZhu</em></div>
            <Typography.Text className="pf-site-footer-slogan">你说，它筑。</Typography.Text>
            <div className="pf-site-footer-sub">16 套手写骨架 · 零代码生成 · 由你亲口用词句搭成</div>
          </div>
        </div>
        <div className="pf-site-footer-share">
          <Button
            className="pf-site-footer-copy-btn"
            size="small"
            icon={<CopyOutlined />}
            onClick={copyLink}
          >
            复制本站链接
          </Button>
          <span className="pf-site-footer-share-cap">
            <LinkOutlined /> 地址常新，复制链接分享给朋友
          </span>
        </div>
      </div>
      <div className="pf-site-footer-rule">
        本站由言筑生成 · 一段提示词，一个只属于你的页面
      </div>
    </footer>
  );
}
