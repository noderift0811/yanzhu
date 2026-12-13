# -*- coding: utf-8 -*-
"""
言筑介绍视频 · 渲染流水线

输入：pf-video-demo.mjs 产出的 <src>/timeline.json + <src>/video/*.webm
输出：docs/video/言筑-介绍视频.mp4（1920x1080 / 25fps / H.264 / 硬字幕 / 无音轨）

两件事都由镜头标记驱动，不写死秒数：
  1. 分段变速：模型等待、页面刷新、装修思考这些空转段加速；五步 Agent 保持原速可数
  2. 字幕对时：每条字幕绑定两个标记，端点先经变速映射再写进 ASS

用法：
    python make_video.py [--src 素材目录] [--out 输出文件] [--plan 只打印计划不渲染]
"""
import argparse
import glob
import json
import os
import subprocess
import sys

FPS = 25
W, H = 1920, 1080
ART = "C:/Users/Administrator/.workbuddy/tmp/video-demo2"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "言筑-介绍视频.mp4")

TITLE = "言筑 YanZhu"
TEAM = "未命名者  ·  绵阳城市学院"
REPO = "github.com/noderift0811/yanzhu"
KICKER = "第九届传智杯 · AI WEB 网页开发挑战赛"

INTRO_DUR = 2.4
OUTRO_DUR = 3.4

# ---------------------------------------------------------------- 分段变速
# (起标记, 终点偏移, 止标记, 终点偏移, 倍速)
# 只压等待，不动内容：五步 Agent、AI 装修的思考步骤都按原速走。
SEGS = [
    ("START", 0.0, "M0.login", 0.0, 1.60),   # 首屏加载
    ("M0.login", 0.0, "M2.registered", 0.0, 1.20),  # 登录 → 注册（打字的真实节奏）
    ("M2.registered", 0.0, "M3.start", 0.0, 1.70),  # 选场景
    ("M3.start", 0.0, "M4.brief", 0.0, 1.90),       # 开站页 → 填限定词
    ("M4.brief", 0.0, "M5.agent-start", 0.0, 1.00),
    ("M5.agent-start", 0.0, "M6.agent-done", 0.0, 1.00),   # 五步：原速，可数
    ("M6.agent-done", 0.0, "M6.agent-done", 0.95, 2.50),  # 点进专属页面后的取数空白，快带过
    ("M6.agent-done", 0.95, "M7.reveal", 0.0, 1.00),
    ("M7.reveal", 0.0, "M9.typed", 0.0, 1.00),
    ("M9.typed", 0.0, "M10.chat", 0.0, 1.60),       # 等模型回复
    ("M10.chat", 0.0, "M11.reload", 0.0, 1.00),
    ("M11.reload", 0.0, "M12.persist", 0.0, 4.00),  # 刷新重建动画
    ("M12.persist", 0.0, "M13.deco-input", 0.0, 1.70),
    ("M13.deco-input", 0.0, "M14.deco-result", 0.0, 1.00),  # 装修思考五步：原速
    ("M14.deco-result", 0.0, "M15.deco-applied", 0.0, 2.00),
    ("M15.deco-applied", 0.0, "M17.personas", 0.0, 1.75),
    ("M17.personas", 0.0, "END", 0.30, 1.00),
]

# ---------------------------------------------------------------- 字幕表
# (文本, 起标记, 起点偏移, 止标记, 终点偏移)
# 每屏只留一句、4~6 字/秒——介绍片靠字幕传达口播，读不过来等于没讲。
CUES = [
    ("我们都见过 AI 生成网页。", "M0.login", 0.5, "M0.login", 4.2),
    ("但你见过 AI 交付一个「家」吗？", "M0.login", 4.3, "M1.form", -0.2),
    ("言筑不是对话框。", "M2.registered", 0.3, "M2.registered", 3.2),
    ("场景定下来，生成就受它约束。", "M2.registered", 3.3, "M3.start", 0.8),
    ("几个词，它搭出一整个网站。", "M3.start", 0.9, "M3.start", 5.0),
    ("温柔、安静、话不多，每句都接得住。", "M3.start", 5.1, "M4.brief", -0.2),
    ("它怎么搭的，摊开给你看。", "M4.brief", 0.3, "M5.agent-start", 0.9),
    ("第一步检索，第二步先想这页该有什么。", "M5.agent-start", 1.3, "M5.step2", 0.2),
    ("第三步生成，整页内容由它定。", "M5.step2", 0.3, "M5.step2", 3.0),
    ("不套模板，结构、文案、配色都从零来。", "M5.step2", 3.1, "M5.step3", 0.4),
    ("第四步校验，第五步兜底。", "M5.step3", 0.1, "M6.agent-done", -0.1),
    ("这一页的每一块，都是它为你定的。", "M7.reveal", 0.2, "M8.site", 1.2),
    ("第一次搭建之后，言筑自己就退场了。", "M8.site", 0.1, "M9.typed", -0.1),
    ("每一句，它都接得住。", "M9.typed", 0.5, "M9.typed", 4.4),
    ("回复完，它还替我想好接下来能问什么。", "M9.typed", 4.5, "M10.chat", -0.1),
    ("刷新一下，还是这张页。", "M11.reload", 0.15, "M12.persist", -0.15),
    ("站点交付了，它还在长。", "M12.persist", 1.3, "M13.deco-input", -0.2),
    ("我说一句「加朵花」，它就真放了一朵花。", "M13.deco-input", 0.2, "M13.deco-input", 3.6),
    ("连改哪里，都一步步告诉我。", "M13.deco-input", 3.7, "M14.deco-result", -0.5),
    ("配色和摆件先预览，我点头才保存。", "M14.deco-result", -0.4, "M14.deco-result", 4.4),
    ("右下角的伙伴，记得我们聊过什么。", "M15.deco-applied", 0.2, "M16.pet", 2.4),
    ("每个人格，都长成自己的界面。", "M17.personas", 0.3, "M17.personas", 2.8),
    ("风格库十六套，都只是备选。", "M17.personas", 2.9, "M18.gallery", 1.3),
    ("言筑，你说，它筑。", "M18.gallery", 1.4, "END", 0.28),
]

ASS_STYLE = ("Style: Sub,Microsoft YaHei,60,&H00F7F1E6,&H00F7F1E6,&H001A1613,&H64000000,-1,0,0,0,"
             "100,100,0.6,0,3,4,2,2,120,120,80,1")
ASS_HEAD = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
"""


def run(cmd, cwd=None):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        sys.stderr.write("FAILED: " + " ".join(cmd) + "\n" + (p.stderr or "")[-2500:] + "\n")
        raise SystemExit(1)
    return p.stdout


def ts(sec):
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int(sec % 3600 // 60)
    s = int(sec % 60)
    cs = int(round((sec - int(sec)) * 100))
    if cs == 100:
        s, cs = s + 1, 0
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def wrap(text, limit=17):
    if len(text) <= limit:
        return text
    best, score_best = -1, 1e9
    for i, ch in enumerate(text):
        if ch in "，、。；：":
            d = abs(i - len(text) / 2)
            if d < score_best:
                best, score_best = i, d
    if best <= 0:
        return text
    return text[: best + 1] + "\\N" + text[best + 1 :]


class TimeMap:
    """原始录屏时间 → 变速后时间。分段线性，字幕和切片共用同一张表。"""

    def __init__(self, segs):
        self.segs = segs  # [(a, b, speed)]
        self.total = sum((b - a) / s for a, b, s in segs)

    def warp(self, t):
        acc = 0.0
        for a, b, s in self.segs:
            if t <= a:
                return acc
            if t <= b:
                return acc + (t - a) / s
            acc += (b - a) / s
        return acc

    def to_raw(self, t):
        """给 cue 反查用（本脚本只需要正向）"""
        acc = 0.0
        for a, b, s in self.segs:
            span = (b - a) / s
            if t <= acc + span:
                return a + (t - acc) * s
            acc += span
        return self.segs[-1][1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=ART)
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()

    src = os.path.abspath(a.src)
    work = os.path.join(src, "build")
    os.makedirs(work, exist_ok=True)

    tl = json.load(open(os.path.join(src, "timeline.json"), encoding="utf-8"))
    marks = {m["name"]: m["ms"] / 1000.0 for m in tl["marks"]}
    for must in ("M0.login", "M17.personas", "END"):
        if must not in marks:
            print(f"!! 时间线缺 {must}，素材不可用")
            raise SystemExit(2)

    # 分段表
    segs, cursor = [], ["START"]
    for sm, so, em, eo, sp in SEGS:
        s = 0.0 if sm == "START" else marks[sm] + so
        e = marks[em] + eo
        if e <= s:
            continue
        segs.append((s, e, sp))
    tm = TimeMap(segs)

    print(f"原始素材 {marks['END']:.1f}s → 变速后正片 {tm.total:.1f}s")
    for a_, b_, sp in segs:
        print(f"  {a_:7.2f} → {b_:7.2f}  x{sp:.2f}  = {(b_ - a_) / sp:6.2f}s")

    # 字幕
    rows = []
    for text, sm, so, em, eo in CUES:
        if sm not in marks or em not in marks:
            print(f"  [skip] 缺标记: {text}")
            continue
        s = tm.warp(max(0.0, marks[sm] + so))
        e = tm.warp(marks[em] + eo)
        rows.append((s, e, text))
    rows.sort()
    fixed = []
    prev_end = 0.0
    for i, (s, e, text) in enumerate(rows):
        s = max(s, prev_end + 0.03)
        nxt = rows[i + 1][0] if i + 1 < len(rows) else e
        e = min(e, max(s + 0.6, nxt - 0.03))
        if e - s < 0.8:
            print(f"  [drop] 窗口 {e - s:.2f}s 读不完: {text}")
            continue
        cps = len(text) / (e - s)
        flag = "  <- 偏快" if cps > 7.0 else ""
        print(f"  {s:6.2f} → {e:6.2f} ({e - s:4.1f}s {cps:4.1f}字/s){flag}  {text}")
        fixed.append((s, e, text))
        prev_end = e

    if a.plan:
        print(f"\n预计成片 {tm.total + INTRO_DUR + OUTRO_DUR:.1f}s")
        return

    webms = sorted(glob.glob(os.path.join(src, "video", "*.webm")), key=os.path.getmtime)
    if not webms:
        print("!! 没有 webm")
        raise SystemExit(2)

    # 1. webm → 基准流
    run(["ffmpeg", "-y", "-v", "error", "-i", webms[-1],
         "-vf", f"fps={FPS},scale={W}:{H}:flags=lanczos,setsar=1",
         "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
         "-an", os.path.join(work, "base.mp4")])

    # 2. 分段变速 + 拼接
    n = len(segs)
    parts = [f"[0:v]split={n}" + "".join(f"[s{i}]" for i in range(n))]
    for i, (s, e, sp) in enumerate(segs):
        parts.append(f"[s{i}]trim=start={s:.3f}:end={e:.3f},setpts=(PTS-STARTPTS)/{sp}[v{i}]")
    parts.append("".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[out]")
    graph = ";".join(parts)
    run(["ffmpeg", "-y", "-v", "error", "-i", "base.mp4", "-filter_complex", graph,
         "-map", "[out]", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
         "-pix_fmt", "yuv420p", "-an", "warped.mp4"], cwd=work)

    # 3. 字幕 + 首尾卡（ass 用相对路径，避开 Windows 盘符冒号）
    film = os.path.join(work, "film.ass")
    ev = ["[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    for s, e, text in fixed:
        ev.append(f"Dialogue: 0,{ts(s)},{ts(e)},Sub,,0,0,0,,{wrap(text)}")
    open(film, "w", encoding="utf-8").write(ASS_HEAD + ASS_STYLE + "\n\n" + "\n".join(ev) + "\n")

    intro = os.path.join(work, "intro.ass")
    head = ASS_HEAD + "\n".join([
        "Style: Kicker,Microsoft YaHei,30,&H00B9A992,&H00B9A992,&H001E1A17,&H00000000,0,0,0,0,100,100,3,0,1,0,0,5,0,0,0,1",
        "Style: Big,Microsoft YaHei,104,&H00F7F1E6,&H00F7F1E6,&H001E1A17,&H00000000,-1,0,0,0,100,100,1,0,1,0,0,5,0,0,0,1",
        "Style: Hi,Microsoft YaHei,104,&H003A56B0,&H003A56B0,&H001E1A17,&H00000000,-1,0,0,0,100,100,1,0,1,0,0,5,0,0,0,1",
        "Style: Foot,Microsoft YaHei,28,&H009A8D7C,&H009A8D7C,&H001E1A17,&H00000000,0,0,0,0,100,100,2,0,1,0,0,5,0,0,0,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        f"Dialogue: 0,0:00:00.15,0:00:{INTRO_DUR - 0.1:.2f},Kicker,,0,0,0,,{{\\pos(960,318)\\fad(300,140)\\fsp(5)}}{KICKER}",
        f"Dialogue: 0,0:00:00.30,0:00:{INTRO_DUR - 0.1:.2f},Big,,0,0,0,,{{\\pos(960,450)\\fad(360,140)}}AI 交付的不是网页",
        f"Dialogue: 0,0:00:00.70,0:00:{INTRO_DUR - 0.1:.2f},Hi,,0,0,0,,{{\\pos(960,580)\\fad(400,140)}}是「家」",
        f"Dialogue: 0,0:00:01.15,0:00:{INTRO_DUR - 0.1:.2f},Foot,,0,0,0,,{{\\pos(960,700)\\fad(320,140)}}一个能天天回来的网站",
    ]) + "\n"
    open(intro, "w", encoding="utf-8").write(head)

    outro = os.path.join(work, "outro.ass")
    head = ASS_HEAD + "\n".join([
        "Style: Brand,Microsoft YaHei,110,&H003A56B0,&H003A56B0,&HF4EFE4,&H00000000,-1,0,0,0,100,100,1,0,1,0,0,5,0,0,0,1",
        "Style: Slogan,Microsoft YaHei,54,&H0030353A,&H0030353A,&HF4EFE4,&H00000000,0,0,0,0,100,100,5,0,1,0,0,5,0,0,0,1",
        "Style: Team,Microsoft YaHei,32,&H0058626E,&H0058626E,&HF4EFE4,&H00000000,0,0,0,0,100,100,2,0,1,0,0,5,0,0,0,1",
        "Style: Repo,Microsoft YaHei,26,&H00687078,&H00687078,&HF4EFE4,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        f"Dialogue: 0,0:00:00.10,0:00:{OUTRO_DUR:.2f},Brand,,0,0,0,,{{\\pos(960,400)\\fad(420,200)}}{TITLE}",
        f"Dialogue: 0,0:00:00.55,0:00:{OUTRO_DUR:.2f},Slogan,,0,0,0,,{{\\pos(960,545)\\fad(420,200)}}你说，它筑",
        f"Dialogue: 0,0:00:01.15,0:00:{OUTRO_DUR:.2f},Team,,0,0,0,,{{\\pos(960,690)\\fad(400,200)}}{TEAM}",
        f"Dialogue: 0,0:00:01.65,0:00:{OUTRO_DUR:.2f},Repo,,0,0,0,,{{\\pos(960,745)\\fad(400,200)}}{REPO}",
    ]) + "\n"
    open(outro, "w", encoding="utf-8").write(head)

    run(["ffmpeg", "-y", "-v", "error", "-i", "warped.mp4", "-vf", "ass=film.ass",
         "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-an", "main.mp4"], cwd=work)
    run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=0x1E1A17:s={W}x{H}:d={INTRO_DUR}:r={FPS}",
         "-vf", "ass=intro.ass", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
         "-pix_fmt", "yuv420p", "-an", "intro.mp4"], cwd=work)
    run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=0xF4EFE4:s={W}x{H}:d={OUTRO_DUR}:r={FPS}",
         "-vf", "ass=outro.ass", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
         "-pix_fmt", "yuv420p", "-an", "outro.mp4"], cwd=work)

    open(os.path.join(work, "concat.txt"), "w", encoding="utf-8").write(
        "file 'intro.mp4'\nfile 'main.mp4'\nfile 'outro.mp4'\n")
    out_abs = os.path.abspath(a.out)
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", "concat.txt",
         "-c", "copy", "-movflags", "+faststart", out_abs], cwd=work)

    dur = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", out_abs], capture_output=True, text=True).stdout.strip()
    print(f"\n成片 {out_abs}\n时长 {float(dur):.2f}s（正片 {tm.total:.1f} + 首卡 {INTRO_DUR} + 落版 {OUTRO_DUR}）")
    if not a.keep:
        for f in ("base.mp4", "warped.mp4", "main.mp4", "intro.mp4"):
            p = os.path.join(work, f)
            if os.path.exists(p):
                os.remove(p)


if __name__ == "__main__":
    main()
