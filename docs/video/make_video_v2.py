"""言筑介绍视频 v2：主片不动，往后接「护栏 → 带走 → 退路 → 未来 → 落版」。

三段各自处理再拼接，好处是任何一段出问题都不必重跑全部：
  1) main   直接裁现有成片前 84.88 秒（首卡 + 正片到画廊结束），一个像素都不重画
  2) extra  新录的追加段：按打点变速 + 烧字幕（相对 E0.chat 为 0）
  3) cards  五张静态卡：降级链 / 三页路线图 / 落版，拼接后统一烧一条字幕

用法：
  python make_video_v2.py --plan     # 只看字幕节奏与总时长
  python make_video_v2.py            # 渲染
  python make_video_v2.py --keep     # 保留中间文件
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from make_video import ASS_HEAD, ASS_STYLE, INTRO_DUR, TimeMap, run, ts, wrap  # noqa: E402

MAIN = os.path.join(HERE, "言筑-介绍视频.mp4")
MAIN_CUT = 84.88  # 首卡 2.4 + 正片 82.48（画廊镜头结束）

EXTRA_ART = "C:/Users/Administrator/.workbuddy/tmp/video-extra"
CARDS_DIR = os.path.join(HERE, "cards")
WORK = "C:/Users/Administrator/.workbuddy/tmp/video-build-v2"
OUT = os.path.join(HERE, "言筑-介绍视频-v2.mp4")

# ---------------------------------------------------------------- 追加段
# (起标记, 起点偏移, 止标记, 终点偏移, 倍速)
SEGS_E = [
    ("E0.chat", 0.0, "E1.guard", 0.0, 1.20),        # 打字：压一点，但不至于看不清
    ("E1.guard", 0.0, "E2.reply", 0.0, 2.50),       # 等首 token，最长的一段死时间
    ("E2.reply", 0.0, "E3.reply-done", 0.0, 1.40),  # 流式吐字，略快
    ("E3.reply-done", 0.0, "E4.prompt", 0.0, 1.00), # 停在求助资源上，原速
    ("E4.prompt", 0.0, "E4b.card", 0.0, 1.00),      # 内容卡浮出
    ("E4b.card", 0.0, "E5.html", 0.0, 1.00),        # 卡片停留 + 收菜单 + 下载
    ("E5.html", 0.0, "E6.opened", 0.0, 1.00),
    ("E6.opened", 0.0, "E7.scrolled", 0.0, 1.00),   # 导出的页面，原速看
    ("E7.scrolled", 0.0, "END", 0.0, 1.00),
]

# (文本, 起标记, 起点偏移, 止标记, 终点偏移)
CUES_E = [
    ("它不是什么都接，也不是什么都说。", "E0.chat", 0.4, "E1.guard", -0.4),
    ("越界的话，它不回避，也不说教。", "E1.guard", 0.4, "E2.reply", -0.3),
    ("把求助的方式，递到你手上。", "E2.reply", 0.3, "E2.reply", 3.0),
    ("不是甩一句「想开点」就完事。", "E2.reply", 3.1, "E3.reply-done", -1.1),
    ("还能把它整个带走。", "E3.reply-done", 0.2, "E3.reply-done", 1.9),
    ("它脑子里那套设定，也一并交给你。", "E3.reply-done", 2.0, "E4b.card", 0.6),
    ("说了什么、被什么约束，全都写着。", "E4b.card", 0.6, "E4b.card", 3.0),
    ("整个网站，也能存成一个文件。", "E4b.card", 3.4, "E5.html", -0.2),
    ("双击就能打开，连字号都没变。", "E6.opened", 0.3, "E6.opened", 3.5),
    ("一路滚到底，页脚也还在。", "E6.opened", 3.6, "E7.scrolled", -0.4),
    ("不连服务器也能跑。", "E7.scrolled", 0.2, "END", -0.2),
]

# ---------------------------------------------------------------- 卡片段
# (文件, 时长秒)
CARD_SEQ = [
    ("c1-fallback.png", 5.5),   # 降级链
    ("p1-roadmap.png", 4.5),    # 近两周
    ("p2-roadmap.png", 4.5),    # 1–3 个月
    ("p3-roadmap.png", 4.5),    # 还没开始
    ("e-outro.png", 5.0),       # 落版
]

# 卡片段字幕：绝对时间（相对 cards.mp4 起点）
CARD_CUES = [
    ("模型挂了怎么办？任何一步都有下一手。", 0.4, 4.8),
    ("下一步，先把已经有的补完。", 6.0, 9.6),
    ("再远一点，让入口更宽。", 10.5, 14.1),
    ("这些还没做，不装成做完了。", 15.0, 18.6),
]


def ensure_work(keep: bool) -> None:
    if os.path.isdir(WORK) and not keep:
        shutil.rmtree(WORK, ignore_errors=True)
    os.makedirs(WORK, exist_ok=True)


def load_marks() -> tuple[dict, float, float]:
    path = os.path.join(EXTRA_ART, "timeline.json")
    data = json.load(open(path, encoding="utf-8"))
    marks = {m["name"]: m["ms"] / 1000 for m in data["marks"]}
    return marks, marks["E0.chat"], marks["END"]


def build_timemap(marks: dict, base: float) -> TimeMap:
    segs = []
    for sm, so, em, eo, sp in SEGS_E:
        a = marks[sm] + so - base
        b = marks[em] + eo - base
        if b > a:
            segs.append((a, b, sp))
    return TimeMap(segs)


def plan(marks: dict, base: float) -> tuple[TimeMap, list]:
    tm = build_timemap(marks, base)
    rows = []
    for text, sm, so, em, eo in CUES_E:
        s = tm.warp(max(0.0, marks[sm] + so - base))
        e = tm.warp(marks[em] + eo - base)
        rows.append((s, e, text))
    rows.sort()
    fixed, prev = [], 0.0
    for i, (s, e, text) in enumerate(rows):
        s = max(s, prev + 0.03)
        nxt = rows[i + 1][0] if i + 1 < len(rows) else e
        e = min(e, max(s + 0.6, nxt - 0.03))
        if e - s < 0.8:
            print(f"  [drop] 窗口 {e - s:.2f}s 读不完: {text}")
            continue
        cps = len(text) / (e - s)
        flag = "  <- 偏快" if cps > 7.0 else ("  <- 偏慢" if cps < 3.0 else "")
        print(f"  {s:6.2f} → {e:6.2f} ({e - s:4.1f}s {cps:4.1f}字/s){flag}  {text}")
        fixed.append((s, e, text))
        prev = e
    return tm, fixed


def build_main() -> str:
    out = os.path.join(WORK, "main.mp4")
    run([
        "ffmpeg", "-y", "-v", "error", "-i", MAIN, "-t", f"{MAIN_CUT:.3f}",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-pix_fmt", "yuv420p", "-r", "25", "-an", out,
    ])
    return out


def build_extra(marks: dict, base: float, end: float, fixed: list) -> str:
    webm = max(glob.glob(os.path.join(EXTRA_ART, "video", "*.webm")), key=os.path.getmtime)
    # 1. 只取 E0.chat → 结束，转成统一规格
    base_mp4 = os.path.join(WORK, "extra-base.mp4")
    run([
        "ffmpeg", "-y", "-v", "error", "-ss", f"{base:.3f}", "-to", f"{end:.3f}", "-i", webm,
        "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-pix_fmt", "yuv420p", "-r", "25", "-an", base_mp4,
    ])

    # 2. 分段变速（与字幕共用同一张映射表）
    tm = build_timemap(marks, base)
    segs = [(a, b, s) for a, b, s in tm_segs(marks, base)]
    if not segs:
        raise SystemExit("追加段没有有效分段")
    parts, labels = [], []
    for i, (a, b, sp) in enumerate(segs):
        parts.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=(PTS-STARTPTS)/{sp}[v{i}]")
        labels.append(f"[v{i}]")
    graph = ";".join(parts) + ";" + "".join(labels) + f"concat=n={len(segs)}:v=1:a=0[out]"
    warped = os.path.join(WORK, "extra-warped.mp4")
    run([
        "ffmpeg", "-y", "-v", "error", "-i", base_mp4, "-filter_complex", graph,
        "-map", "[out]", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-pix_fmt", "yuv420p", "-an", warped,
    ])

    # 3. 烧字幕
    ass = os.path.join(WORK, "extra.ass")
    ev = ["[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    for s, e, text in fixed:
        ev.append(f"Dialogue: 0,{ts(s)},{ts(e)},Sub,,0,0,0,,{wrap(text)}")
    with open(ass, "w", encoding="utf-8") as f:
        f.write(ASS_HEAD + ASS_STYLE + "\n\n" + "\n".join(ev) + "\n")

    out = os.path.join(WORK, "extra.mp4")
    run([
        "ffmpeg", "-y", "-v", "error", "-i", warped,
        "-vf", "ass=extra.ass", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-pix_fmt", "yuv420p", "-an", out,
    ], cwd=WORK)
    return out


def tm_segs(marks: dict, base: float) -> list:
    segs = []
    for sm, so, em, eo, sp in SEGS_E:
        a = marks[sm] + so - base
        b = marks[em] + eo - base
        if b > a:
            segs.append((a, b, sp))
    return segs


def build_cards() -> str:
    seg_files = []
    for i, (name, dur) in enumerate(CARD_SEQ):
        src = os.path.join(CARDS_DIR, name)
        if not os.path.isfile(src):
            raise SystemExit(f"缺卡片：{src}")
        seg = os.path.join(WORK, f"card{i}.mp4")
        run([
            "ffmpeg", "-y", "-v", "error", "-loop", "1", "-t", f"{dur:.2f}", "-i", src,
            "-vf", "scale=1920:1080,fps=25,format=yuv420p",
            "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-an", seg,
        ])
        seg_files.append(seg)

    lst = os.path.join(WORK, "cards.txt")
    with open(lst, "w", encoding="utf-8") as f:
        for s in seg_files:
            f.write(f"file '{os.path.basename(s)}'\n")
    raw = os.path.join(WORK, "cards-raw.mp4")
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", "cards.txt",
         "-c", "copy", raw], cwd=WORK)

    ev = ["[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    for text, s, e in CARD_CUES:
        ev.append(f"Dialogue: 0,{ts(s)},{ts(e)},Sub,,0,0,0,,{wrap(text)}")
    ass = os.path.join(WORK, "cards.ass")
    with open(ass, "w", encoding="utf-8") as f:
        f.write(ASS_HEAD + ASS_STYLE + "\n\n" + "\n".join(ev) + "\n")

    out = os.path.join(WORK, "cards.mp4")
    run([
        "ffmpeg", "-y", "-v", "error", "-i", raw,
        "-vf", "ass=cards.ass", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-pix_fmt", "yuv420p", "-an", out,
    ], cwd=WORK)
    return out


def concat(parts: list[str]) -> str:
    lst = os.path.join(WORK, "final.txt")
    with open(lst, "w", encoding="utf-8") as f:
        for p in parts:
            f.write(f"file '{p.replace(os.sep, '/')}'\n")
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst,
         "-c", "copy", "-movflags", "+faststart", OUT])
    return OUT


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()

    marks, base, end = load_marks()
    tm, fixed = plan(marks, base)
    card_total = sum(d for _, d in CARD_SEQ)
    total = MAIN_CUT + tm.total + card_total
    print(f"\n主片 {MAIN_CUT:.2f}s + 追加 {tm.total:.2f}s + 卡片 {card_total:.2f}s = 成片 {total:.1f}s")
    if a.plan:
        print("\n卡片段字幕：")
        for text, s, e in CARD_CUES:
            cps = len(text) / (e - s)
            print(f"  {s:6.2f} → {e:6.2f} ({e - s:4.1f}s {cps:4.1f}字/s)  {text}")
        return

    ensure_work(a.keep)
    print("\n[1/3] 主片")
    p_main = build_main()
    print("[2/3] 追加段")
    p_extra = build_extra(marks, base, end, fixed)
    print("[3/3] 卡片段")
    p_cards = build_cards()
    out = concat([p_main, p_extra, p_cards])
    size = os.path.getsize(out) / 1024 / 1024
    print(f"\n成片 {out}\n{total:.1f}s  {size:.1f} MB")
    if not a.keep:
        shutil.rmtree(WORK, ignore_errors=True)


if __name__ == "__main__":
    main()
