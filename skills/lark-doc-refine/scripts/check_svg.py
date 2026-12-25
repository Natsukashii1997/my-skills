#!/usr/bin/env python3
"""画板 SVG 写入飞书前的自检，可选用无头浏览器渲染成 PNG 供目视检查。

    python3 check_svg.py svg/*.svg
    python3 check_svg.py svg/*.svg --render png/     # 每张渲染一张 PNG，打开看

检查：有 viewBox、宽 1200；所有图形和文字都在画布内（飞书按全部元素的外框缩放，
越界会把内容压小）；粗体英文与中文不混在同一个 <text> 的 tspan 里；不用飞书会降级的
mask、clipPath、pattern 和非阴影 filter。文字宽度按「中文 1 个字号、ASCII 0.58」估算。
退出码：0 通过（要了 --render 时也渲染成功）；1 有错误；2 输入读不了；
3 检查无错误但渲染没完成（找不到浏览器或渲染失败），目视自查还没做，不能算完整通过。
<path> 与 transform 不估算边界，出现时提醒，越界要靠渲染图和写入后的 board_bbox.py 核对。
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

NS = "{http://www.w3.org/2000/svg}"


def headless_shells():
    """Playwright 装在本机的 chrome-headless-shell，版本号大的在前。
    脚本有时在临时 HOME 下跑（#222），所以家目录再从系统账户取一次。"""
    custom = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if custom and custom != "0":
        roots = [custom]
    else:
        homes = [os.path.expanduser("~")]
        try:
            import pwd
            homes.append(pwd.getpwuid(os.getuid()).pw_dir)
        except (ImportError, KeyError):
            pass
        cache = "Library/Caches/ms-playwright" if sys.platform == "darwin" else ".cache/ms-playwright"
        roots = [os.path.join(h, cache) for h in homes]
    found = {str(p) for r in roots for p in Path(r).glob("chromium_headless_shell-[0-9]*/*/chrome-headless-shell")
             if os.access(p, os.X_OK)}
    return sorted(found, key=lambda p: int(re.search(r"chromium_headless_shell-(\d+)", p).group(1)), reverse=True)


# CHROME_BIN 优先。不自动用正式版 Chrome：后台实例会被 macOS 登记成用户在用的 Chrome，
# 它退出时用户点 Chrome 会弹「已不能再打开」（#284）。
CHROME_CANDIDATES = ([os.environ["CHROME_BIN"]] if os.environ.get("CHROME_BIN")
                     else [*headless_shells(), "/Applications/Chromium.app/Contents/MacOS/Chromium"])
CJK = re.compile(r"[　-鿿＀-￯]")
LATIN = re.compile(r"[A-Za-z]")


def tw(s, size):
    return sum(size if ord(ch) > 255 else size * 0.58 for ch in s)


def num(v, default=0.0):
    try:
        return float(re.sub(r"px$", "", str(v)))
    except (TypeError, ValueError):
        return default


def bold(el, inherited=False):
    fw = el.get("font-weight")
    if fw is None:
        return inherited
    return fw in ("bold", "bolder") or (fw.isdigit() and int(fw) >= 600)


def check(path, want_width):
    errs, warns = [], []
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as e:
        return ["读不了：%s" % e], [], None
    vb = root.get("viewBox")
    if not vb:
        return ["没有 viewBox"], [], None
    x0, y0, W, H = [num(v) for v in vb.replace(",", " ").split()]
    if (x0, y0) != (0, 0):
        warns.append("viewBox 起点不是 0 0：%s" % vb)
    if want_width and W != want_width:
        warns.append("宽 %g，标准是 %d" % (W, want_width))
    tol = 0.5

    def out(desc, a, b, c, d):
        if a < x0 - tol or b < y0 - tol or c > x0 + W + tol or d > y0 + H + tol:
            errs.append("越界 %s：[%.0f,%.0f → %.0f,%.0f]，画布 %gx%g" % (desc, a, b, c, d, W, H))

    for el in root.iter():
        tag = el.tag.replace(NS, "")
        if tag == "path" or el.get("transform"):
            warns.append("<%s> 用了 %s，本脚本不估算其边界，以渲染图和 board_bbox.py 为准" % (tag, "path" if tag == "path" else "transform"))
        if tag in ("mask", "clipPath", "pattern", "foreignObject", "image"):
            warns.append("用了 <%s>，飞书会降级成图片或丢失" % tag)
        if tag == "filter":
            kids = {k.tag.replace(NS, "") for k in el}
            if kids - {"feDropShadow"}:
                warns.append("filter 里有阴影以外的效果 %s，飞书可能降级" % sorted(kids))
        if tag == "rect" and el.get("width"):
            x, y, w, h = (num(el.get(k)) for k in ("x", "y", "width", "height"))
            out("rect", x, y, x + w, y + h)
        elif tag == "circle":
            cx, cy, r = (num(el.get(k)) for k in ("cx", "cy", "r"))
            out("circle", cx - r, cy - r, cx + r, cy + r)
        elif tag == "ellipse":
            cx, cy, rx, ry = (num(el.get(k)) for k in ("cx", "cy", "rx", "ry"))
            out("ellipse", cx - rx, cy - ry, cx + rx, cy + ry)
        elif tag == "line":
            x1, y1, x2, y2 = (num(el.get(k)) for k in ("x1", "y1", "x2", "y2"))
            out("line", min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
        elif tag in ("polygon", "polyline"):
            pts = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", el.get("points", ""))]
            xs, ys = pts[0::2], pts[1::2]
            if xs and ys:
                out(tag, min(xs), min(ys), max(xs), max(ys))
        elif tag == "text":
            s = "".join(el.itertext())
            size = num(el.get("font-size"), 16)
            x, y = num(el.get("x")), num(el.get("y"))
            w = tw(s, size)
            anchor = el.get("text-anchor", "start")
            left = x - w / 2 if anchor == "middle" else x - w if anchor == "end" else x
            out("text「%s」" % s[:16], left, y - size, left + w, y + size * 0.3)
            spans = [t for t in el if t.tag.replace(NS, "") == "tspan"]
            if spans:
                tb = bold(el)
                bold_latin = any(bold(t, tb) and LATIN.search("".join(t.itertext())) for t in spans)
                has_cjk = bool(CJK.search(s))
                if bold_latin and has_cjk:
                    errs.append("text「%s」：粗体英文和中文混在一个 text 的 tspan 里，飞书会叠字，拆成独立 <text>" % s[:20])
    return errs, warns, (W, H)


def render(svg, png_dir, size):
    """渲染前给 3 秒虚拟时间，等字体就绪再截图。返回 (是否成功, 说明)。"""
    chrome = next((c for c in CHROME_CANDIDATES if Path(c).exists()), None) or shutil.which("google-chrome")
    if not chrome:
        return False, ("找不到无头浏览器，渲染没做。先运行 npx playwright install chromium-headless-shell，"
                       "或用 CHROME_BIN 指定浏览器")
    png_dir.mkdir(parents=True, exist_ok=True)
    out = png_dir / (Path(svg).stem + ".png")
    W, H = size
    # --use-mock-keychain / --password-store=basic: avoid the macOS "keychain not found" dialog (issue #222).
    cmd = [chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars",
           "--use-mock-keychain", "--password-store=basic",
           "--window-size=%d,%d" % (W, H), "--virtual-time-budget=3000", "--screenshot=%s" % out.resolve(),
           Path(svg).resolve().as_uri()]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=60)
    except (subprocess.SubprocessError, OSError) as e:
        return False, "渲染失败：%s" % e
    if not out.exists() or out.stat().st_size == 0:
        return False, "渲染失败：没有生成 PNG"
    return True, "已渲染 %s，打开看一遍" % out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("svgs", nargs="+")
    ap.add_argument("--width", type=int, default=1200, help="标准宽度，0 表示不查")
    ap.add_argument("--render", metavar="PNG_DIR", help="用无头浏览器渲染 PNG 到该目录")
    a = ap.parse_args(argv)
    bad = unreadable = render_missing = 0
    for p in a.svgs:
        errs, warns, size = check(p, a.width)
        status = "不通过" if errs else "通过"
        print("== %s：%s（%d 错误，%d 提醒）" % (p, status, len(errs), len(warns)))
        for e in errs:
            print("ERROR " + e)
        for w in warns:
            print("WARN  " + w)
        if size is None:
            unreadable += 1
            continue
        bad += bool(errs)
        if a.render:
            ok, msg = render(p, Path(a.render), size)
            print(("" if ok else "RENDER ") + msg)
            render_missing += not ok
    if unreadable:
        return 2
    if bad:
        return 1
    return 3 if render_missing else 0


if __name__ == "__main__":
    sys.exit(main())
