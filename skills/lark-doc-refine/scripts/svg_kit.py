#!/usr/bin/env python3
"""飞书画板 SVG 模板：卡片、胶囊、光晕、箭头、底部「结论」条，1200 宽。

只用标准库。风格来自管培生培训系列已验收的画板（2026-12）。要点：
- 光晕收在画布内：飞书按全部元素的外框缩放画板，画出 viewBox 外的东西会把内容压小、挤偏。
- 粗体英文和中文不要混在同一个 <text> 的 tspan 里，飞书会叠字；混排用 seg() 拆成多个 <text>。
- 每行文字用 fit() 做宽度自检，写完看 WARN 是否为空。

    import sys; sys.path.insert(0, "<本技能目录>/scripts")
    from svg_kit import *
    W, H = 1200, 560
    b = head(W, H) + title("标题", "副标题")
    b += card(40, 140, 360, 200) + text(64, 184, "卡片标题", 18, IND_D, True)
    b += conclusion(W, H - 92, "一句话结论")
    save("demo", b, "svg"); assert not WARN, WARN
"""

import math
from pathlib import Path

IND, IND_L, IND_M, IND_D = "#3B4BDB", "#E8EBFF", "#A9B2F5", "#2E3BB8"
TEAL, TEAL_L, TEAL_D = "#12B5A6", "#E6F7F5", "#0E8C80"
ORG, ORG_L, ORG_D = "#F5A623", "#FFF4E0", "#C77E0A"
PUR, PUR_L, PUR_D = "#7B61FF", "#F0ECFF", "#5B3FD9"
GRN, GRN_L, GRN_D = "#2EA043", "#E9F7EC", "#1E7A32"
TXT, SUB, LINE, GRAY_L = "#1F2329", "#646A73", "#E4E6EB", "#F2F3F5"
RED = "#D83931"
FONT = "Noto Sans SC, PingFang SC, Microsoft YaHei, sans-serif"

WARN = []  # fit() 发现的超宽文字


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def tw(s, size):
    """估算文字宽度：中文按 1 个字号宽，ASCII 按 0.58。"""
    return sum(size if ord(ch) > 255 else size * 0.58 for ch in str(s))


def fit(s, size, maxw, tag=""):
    """宽度自检：超出 maxw 记进 WARN。"""
    w = tw(s, size)
    if w > maxw:
        WARN.append("%s「%s」宽 %.0f > %s" % (tag + "：" if tag else "", s, w, maxw))
    return w <= maxw


def head(w, h):
    """画布、阴影与渐变定义、两团光晕（都在画布内）。"""
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" font-family="{FONT}">
<defs>
<filter id="sh"><feDropShadow dx="0" dy="6" stdDeviation="10" flood-color="#1F2329" flood-opacity="0.08"/></filter>
<radialGradient id="glowI"><stop offset="0" stop-color="#E8EBFF"/><stop offset="1" stop-color="#FFFFFF"/></radialGradient>
<radialGradient id="glowT"><stop offset="0" stop-color="#E3F7F5"/><stop offset="1" stop-color="#FFFFFF"/></radialGradient>
<linearGradient id="bar" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#E8EBFF"/><stop offset="1" stop-color="#E3F7F5"/></linearGradient>
</defs>
<rect x="0" y="0" width="{w}" height="{h}" fill="#FFFFFF"/>
<circle cx="{w - 190}" cy="190" r="170" fill="url(#glowI)"/>
<circle cx="170" cy="{h - 170}" r="150" fill="url(#glowT)"/>
'''


def text(x, y, s, size=15, fill=TXT, bold=False, anchor="start"):
    b = ' font-weight="700"' if bold else ""
    a = f' text-anchor="{anchor}"' if anchor != "start" else ""
    return f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}"{b}{a}>{esc(s)}</text>\n'


def title(t, s, w=1200):
    fit(t, 30, w - 120, "标题")
    fit(s, 16, w - 120, "副标题")
    return text(60, 66, t, 30, TXT, True) + text(60, 100, s, 16, SUB)


def lines(x, y, arr, size=15, fill=TXT, gap=None, bold=False, anchor="start", maxw=None, tag=""):
    gap = gap or int(size * 1.55)
    out = ""
    for i, s in enumerate(arr):
        if maxw:
            fit(s, size, maxw, tag)
        out += text(x, y + i * gap, s, size, fill, bold, anchor)
    return out


def seg(x, y, parts, size=15, gap=4):
    """中英混排、粗细混排：每段一个独立 <text>，按估算宽度依次排开。

    parts: [(文字, 颜色, 是否加粗), ...]
    """
    out, cx = "", x
    for s, fill, bold in parts:
        out += text(round(cx, 1), y, s, size, fill, bold)
        cx += tw(s, size) + gap
    return out


def pill(x, y, w, h, label, fill, color, size=14, stroke=None):
    fit(label, size, w - 16, "胶囊")
    st = f' stroke="{stroke}" stroke-width="1.5"' if stroke else ""
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{h / 2}" fill="{fill}"{st}/>\n'
            + text(x + w / 2, y + h / 2 + size * 0.36, label, size, color, True, "middle"))


def card(x, y, w, h, fill="#FFFFFF", stroke=LINE, sw=1.2, rx=16, shadow=True):
    f = ' filter="url(#sh)"' if shadow else ""
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" '
            f'stroke="{stroke}" stroke-width="{sw}"{f}/>\n')


def badge(cx, cy, n, color=IND, r=14):
    """带序号的圆点。"""
    return (f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{color}"/>\n'
            + text(cx, cy + 5, str(n), 14, "#FFFFFF", True, "middle"))


def arrow(x1, y1, x2, y2, color=IND, dash=False, sw=2.2):
    d = ' stroke-dasharray="5 4"' if dash else ""
    ang = math.atan2(y2 - y1, x2 - x1)
    ex, ey = x2 - 7 * math.cos(ang), y2 - 7 * math.sin(ang)
    p1 = (x2 - 9 * math.cos(ang) + 5 * math.sin(ang), y2 - 9 * math.sin(ang) - 5 * math.cos(ang))
    p2 = (x2 - 9 * math.cos(ang) - 5 * math.sin(ang), y2 - 9 * math.sin(ang) + 5 * math.cos(ang))
    return (f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" stroke="{color}" '
            f'stroke-width="{sw}" stroke-linecap="round"{d}/>\n'
            f'<polygon points="{x2:.1f},{y2:.1f} {p1[0]:.1f},{p1[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}" fill="{color}"/>\n')


def conclusion(w, y, s):
    """底部「结论」条：一句话收束整张图。"""
    fit(s, 18, w - 80 - 128, "结论")
    return (f'<rect x="40" y="{y}" width="{w - 80}" height="60" rx="14" fill="url(#bar)"/>\n'
            f'<rect x="64" y="{y + 15}" width="64" height="30" rx="15" fill="{IND}"/>\n'
            + text(96, y + 35, "结论", 15, "#FFFFFF", True, "middle")
            + text(148, y + 36, s, 18, TXT, True))


def save(name, body, out_dir="svg"):
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{name}.svg"
    p.write_text(body + "</svg>\n", encoding="utf-8")
    return p


__all__ = [n for n in dir() if not n.startswith("_") and n not in ("math", "Path")]
