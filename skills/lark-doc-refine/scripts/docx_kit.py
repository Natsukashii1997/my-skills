#!/usr/bin/env python3
"""DocxXML 组件库：按 references/writing-standards.md 生成飞书文档片段。

只用标准库，不依赖任何项目路径。用法：

    import sys; sys.path.insert(0, "<本技能目录>/scripts")
    from docx_kit import *
    doc = Doc()
    doc.add(TITLE("AI 通识培训", "建立理解 AI 的认知框架"))
    doc.add(HEADER("面向 AI 初学者的通识教材……", ["目标一", "目标二"],
                   owner="常浩", version="V1.0", updated="2026-12-16"))
    doc.add(H(1, "人工智能基础"), CORE("人工智能是什么？"))
    doc.save("out/doc.xml")

所有函数接收的文字是「行内 DocxXML」：可以带 <b>、<span>、<a> 等行内标签；
纯文本里的 & < > 先用 esc() 转义。规范依据与语义见 writing-standards.md。
"""

from pathlib import Path

RED = "rgb(216,57,49)"  # 关键结论红，节制使用

# 高亮块语义与配色（emoji, 底色, 边框）。新写只用这里的组合，不临时配色。
CALLOUTS = {
    "def": ("📖", "rgb(240,244,255)", "rgb(130,167,252)"),       # 定义：只放一句话定义
    "tip": ("💡", "rgb(245,246,247)", "rgb(222,224,227)"),       # 提示
    "ask": ("🤔", "rgb(254,255,240)", "rgb(255,242,88)"),        # 课前提问
    "ban": ("🚫", "rgb(255,241,240)", "rgb(251,191,188)"),       # 红线与边界
    "analysis": ("🔍", "rgb(245,246,247)", "rgb(222,224,227)"),  # 分析或推断
    "part": ("📍", "rgb(240,244,255)", "rgb(130,167,252)"),      # 分部横幅（飞书不支持 🧭，见 writing-standards 第 6 条）
    "prompt": ("💬", "rgb(245,246,247)", "rgb(222,224,227)"),    # 给人读的 Prompt 示例
    "good": ("✅", "rgb(240,251,239)", "rgb(142,224,133)"),      # 对比案例：好
    "bad": ("⛔", "rgb(254,241,241)", "rgb(249,142,139)"),       # 对比案例：差
}


def esc(s):
    """纯文本转义成可放进 DocxXML 的文字。"""
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def TITLE(topic, subtitle=None):
    """文档标题，「主题｜副标题」竖线结构（全角竖线）。"""
    t = topic if not subtitle else "%s｜%s" % (topic, subtitle)
    return "<title>%s</title>" % t


def H(n, t, seq=True):
    """标题。一级标题前自动带分割线（常浩 2026-12-16 固定要求）。"""
    s = ' seq="auto"' if seq else ""
    return ("<hr/>" if n == 1 else "") + "<h%d%s>%s</h%d>" % (n, s, t, n)


def P(*xs):
    return "".join("<p>%s</p>" % x for x in xs)


def UL(*xs):
    return "<ul>" + "".join("<li>%s</li>" % x for x in xs) + "</ul>"


def OL(*xs):
    return "<ol>" + "".join("<li>%s</li>" % x for x in xs) + "</ol>"


def B(x):
    return "<b>%s</b>" % x


def EM(x):
    """关键结论：加粗加红，节制使用（默认建议一段不超过一处，lint 超出时提醒）。"""
    return '<b><span text-color="%s">%s</span></b>' % (RED, x)


def LK(title, url):
    return '<a href="%s">%s</a>' % (url, title)


def CALLOUT(kind, inner):
    emoji, bg, border = CALLOUTS[kind]
    return ('<callout emoji="%s" background-color="%s" border-color="%s">%s</callout>'
            % (emoji, bg, border, inner))


def HEADER(positioning, goals, owner, version, updated, goals_label="学习目标", goals_intro=""):
    """文首信息引用块＋分割线：文档定位、目标列表、负责人、版本号、最近更新。

    goals_label 培训类用「学习目标」，方案、手册等用「目标」。
    """
    return ("<blockquote>"
            + P("<b>文档定位</b>：" + positioning,
                "<b>%s</b>：%s" % (goals_label, goals_intro))
            + OL(*goals)
            + P("<b>负责人</b>：" + owner, "<b>版本号</b>：" + version, "<b>最近更新</b>：" + updated)
            + "</blockquote><hr/>")


def ASK(question, items=()):
    """课前提问高亮块（🤔 黄），可选，放在文首信息块之后。"""
    return CALLOUT("ask", P("<b>%s</b>" % question) + (OL(*items) if items else ""))


def PART(title, desc):
    """分部横幅（📍 蓝），自带前置分割线；后面紧跟的一级标题不再另加线，用 H1_AFTER_PART。"""
    return "<hr/>" + CALLOUT("part", P("<b>%s</b>" % title, desc))


def H1_AFTER_PART(t, seq=True):
    """紧跟在分部横幅后面的一级标题：线已在横幅前，不夹在横幅和标题之间。"""
    s = ' seq="auto"' if seq else ""
    return "<h1%s>%s</h1>" % (s, t)


def CORE(q):
    """一级章节标题下的「核心问题」引用块，一句话说清本章要回答的问题。"""
    return "<blockquote><p><b>核心问题</b>：%s</p></blockquote>" % q


def DEF(sentence):
    """定义框（📖 蓝），只放一句话定义；原理正文写在框外。"""
    return CALLOUT("def", P(sentence))


def NOTE(example=None, pitfall=None):
    """概念之后的「示例」「误区」两条列表。"""
    items = []
    if example:
        items.append("<b>示例</b>：" + example)
    if pitfall:
        items.append("<b>误区</b>：" + pitfall)
    return UL(*items)


def CONCEPT(definition, body_paragraphs, example, pitfall):
    """一个概念的标准呈现：定义框一句话 → 原理正文 → 示例、误区两条列表。"""
    return DEF(definition) + P(*body_paragraphs) + NOTE(example, pitfall)


def TIP(title, items=(), text=None):
    inner = P("<b>%s</b>" % title) + (UL(*items) if items else "") + (P(text) if text else "")
    return CALLOUT("tip", inner)


def BAN(title, items=()):
    """红线与边界（🚫 红）。"""
    return CALLOUT("ban", P("<b>%s</b>" % title) + (UL(*items) if items else ""))


def ANALYSIS(*paragraphs):
    """分析或推断（🔍 灰）：和事实分开，读者一眼知道这是判断。"""
    return CALLOUT("analysis", P(*paragraphs))


def PROMPT(*paragraphs):
    """给人读的 Prompt 示例：像人平时说话那样分段，放灰框，不放代码块。"""
    return CALLOUT("prompt", P(*paragraphs))


def T(head, rows, widths=None):
    """原生表格：表头浅灰、设列宽、单元格顶端对齐。"""
    out = "<table>"
    if widths:
        assert len(widths) == len(head), "列宽个数与表头不一致"
        out += "<colgroup>" + "".join('<col width="%d"/>' % w for w in widths) + "</colgroup>"
    out += "<thead><tr>" + "".join(
        '<th background-color="light-gray" vertical-align="top"><p><b>%s</b></p></th>' % h
        for h in head) + "</tr></thead><tbody>"
    for r in rows:
        assert len(r) == len(head), "行的列数与表头不一致：%r" % (r,)
        out += "<tr>" + "".join('<td vertical-align="top"><p>%s</p></td>' % c for c in r) + "</tr>"
    return out + "</tbody></table>"


def CODE(txt, lang="plaintext"):
    """代码块：模板、JSON、命令、结构化示例。

    飞书导入代码块时不解码实体，&lt; 会原样显示，所以正文里不能出现 < > &。
    """
    bad = [c for c in "<>&" if c in txt]
    if bad:
        raise ValueError("代码块里不能有 %s：飞书会原样显示实体，换成文字描述或全角符号" % " ".join(bad))
    return '<pre lang="%s"><code>%s</code></pre>' % (lang, txt)


def WB(name, svg_dir="svg"):
    """SVG 画板。路径相对执行 lark-cli 时的当前目录。"""
    return '<whiteboard type="svg" path="@./%s/%s.svg"></whiteboard>' % (svg_dir, name)


def GRID2(left, right):
    return ('<grid><column width-ratio="0.5">%s</column>'
            '<column width-ratio="0.5">%s</column></grid>' % (left, right))


class Doc:
    """按顺序收集片段，存成一个 DocxXML 文件。"""

    def __init__(self):
        self.parts = []

    def add(self, *xs):
        self.parts.extend(xs)
        return self

    def xml(self):
        return "".join(self.parts)

    def save(self, path):
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(self.xml(), encoding="utf-8")
        return p


__all__ = [n for n in dir() if n.isupper() or n in ("esc", "Doc", "CALLOUT", "CONCEPT")]
