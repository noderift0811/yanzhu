import { useEffect, useState } from "react";
import { Button, Empty, Spin, message } from "antd";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import { request } from "../lib/api.js";
import BuildReveal from "../components/BuildReveal.jsx";
import ChatView from "../components/ChatView.jsx";
import SiteFooter from "../components/SiteFooter.jsx";

// 专属网站主页面：日常访问秒开对话。
// 只有 /build 五步施工完成（带 state.reveal）跳进来、或用户手动「重看建造过程」时才播揭晓动画。
export default function ChatPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const [persona, setPersona] = useState(null);
  const [loading, setLoading] = useState(true);
  const [replay, setReplay] = useState(() => Boolean(location.state?.reveal));

  // 同一路由下换人格 / 新导航时，按本次导航的 state 重新决定是否播放；
  // 刷新会丢掉 history.state，因此刷新后不再重放。
  useEffect(() => {
    setReplay(Boolean(location.state?.reveal));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, location.key]);

  useEffect(() => {
    let live = true;
    setLoading(true);
    request(`/personas/${id}`)
      .then((data) => {
        if (live) setPersona(data);
      })
      .catch((e) => {
        if (live) message.error(e.message);
      })
      .finally(() => {
        if (live) setLoading(false);
      });
    return () => {
      live = false;
    };
  }, [id]);

  // 动画结束清掉路由 state，避免浏览器前进/后退时又重放一次
  const finishReveal = () => {
    setReplay(false);
    if (location.state?.reveal) {
      navigate(location.pathname, { replace: true, state: null });
    }
  };

  if (loading) {
    return (
      <div className="pf-home">
        <div className="pf-chat-loading">
          <Spin />
        </div>
      </div>
    );
  }

  if (!persona) {
    return (
      <div className="pf-home">
        <Empty description="人格不存在或已删除">
          <Button type="primary" onClick={() => navigate("/personas")}>
            返回人格库
          </Button>
        </Empty>
      </div>
    );
  }

  return (
    <div className="pf-home">
      {replay ? (
        <BuildReveal persona={persona} onDone={finishReveal} />
      ) : (
        <>
          <ChatView
            persona={persona}
            onPersonaChange={setPersona}
            onBack={() => navigate("/personas")}
            onReplayBuild={() => setReplay(true)}
          />
          <SiteFooter />
        </>
      )}
    </div>
  );
}
