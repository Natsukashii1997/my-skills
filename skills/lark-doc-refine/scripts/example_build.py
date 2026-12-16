#!/usr/bin/env python3
"""示例组装脚本：新建一篇达标飞书文档的最小骨架，复制后改内容即可。

    python3 example_build.py --out ./build
    # 产物：build/doc.xml、build/svg/flow.svg；随后自动跑 lint_docxml 与 check_svg

配合 lark-doc 的 init-draft（新建时的标准做法）：在 init-draft 返回的 cwd 里执行
    python3 example_build.py --out WORKSPACE --xml-name draft.xml
画板路径写成 @./WORKSPACE/svg/flow.svg，相对当前目录；写入也在这个目录里执行：
    lark-cli docs +create --as user --parent-token WIKI_NODE --content @./WORKSPACE/draft.xml

内容是合成示例，只演示版式，不代表任何真实业务。
"""

import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from docx_kit import (ANALYSIS, ASK, BAN, CODE, CONCEPT, CORE, Doc, EM, H, H1_AFTER_PART,  # noqa: E402
                      HEADER, P, PART, T, TIP, TITLE, UL, WB)
import svg_kit as S  # noqa: E402


def board(out_dir):
    """一张三步流程图：卡片、序号、箭头、底部结论条。"""
    W, H_ = 1200, 520
    b = S.head(W, H_) + S.title("从任务到交付的三个环节", "每个环节都有明确的输入、动作和检查点")
    steps = [
        ("定义任务", ["说清目标、对象", "和完成标准"], S.IND, S.IND_L, S.IND_D),
        ("组织资料", ["给出事实来源", "并标注口径"], S.TEAL, S.TEAL_L, S.TEAL_D),
        ("核验成果", ["对照标准逐项", "检查后再交付"], S.GRN, S.GRN_L, S.GRN_D),
    ]
    CW, G, X0, Y = 340, 50, 55, 150
    for i, (name, desc, c, lt, dk) in enumerate(steps):
        x = X0 + i * (CW + G)
        b += S.card(x, Y, CW, 190, fill=lt, stroke=c, shadow=False)
        b += S.badge(x + 34, Y + 40, i + 1, c)
        b += S.text(x + 60, Y + 47, name, 20, dk, True)
        S.fit(name, 20, CW - 80, "步骤名")
        b += S.lines(x + 30, Y + 100, desc, 16, S.TXT, 28, maxw=CW - 60, tag="步骤说明")
        if i < len(steps) - 1:
            b += S.arrow(x + CW + 6, Y + 95, x + CW + G - 6, Y + 95, S.SUB)
    b += S.conclusion(W, H_ - 100, "三个环节各有检查点，交付质量才可控")
    return S.save("flow", b, out_dir / "svg")


def doc(svg_dir="svg"):
    d = Doc()
    d.add(TITLE("示例培训", "飞书文档标准版式演示"))
    d.add(HEADER("一份演示标准版式的示例文档，展示文首信息、章节结构、概念呈现、表格、代码块与画板的写法。",
                 ["掌握文首信息块与章节结构的固定写法", "掌握概念、对比和示例的标准呈现"],
                 owner="示例负责人", version="V1.0", updated="2026-12-16", goals_label="学习目标"))
    d.add(ASK("课前提问：一份文档怎样才能让读者迅速找到重点？",
              ["标题能否说明主题？", "每章开头能否说明要回答什么问题？"]))
    d.add(PART("第一部分｜结构", "说明文档的骨架如何搭建。"))
    d.add(H1_AFTER_PART("文档结构的组成"))
    d.add(CORE("一篇成体系的飞书文档由哪些固定部分组成？"))
    d.add(H(2, "文首信息与章节"))
    d.add(P("文首信息块交代文档定位、目标、负责人与版本；每个一级章节以核心问题开头。"
            + EM("读者先看到问题，再读到答案") + "，阅读路径因此清晰。"))
    d.add(WB("flow", svg_dir))
    d.add(H(2, "核心概念"))
    d.add(CONCEPT("核心问题：一句话说明本章要回答的问题，放在一级标题下的引用块里。",
                  ["核心问题决定本章的取舍：与问题无关的内容移到别处或删去。"],
                  "「如何判断一项任务是否适合交给 AI？」",
                  "把核心问题写成章节摘要，或写成多个并列问题。"))
    d.add(PART("第二部分｜呈现", "说明各类组件的使用边界。"))
    d.add(H1_AFTER_PART("组件的使用规范"))
    d.add(CORE("不同类型的信息分别用什么组件呈现？"))
    d.add(H(2, "并列与对比"))
    d.add(T(["信息关系", "推荐组件", "说明"], [
        ["并列信息、对比、清单", "原生表格", "表头浅灰，设列宽，顶端对齐"],
        ["模板、JSON、命令", "代码块", "标注语言，正文不含尖括号"],
        ["流程、结构、关系", "SVG 画板", "1200 宽，外框等于画布"],
    ], [200, 160, 460]))
    d.add(H(2, "模板与示例"))
    d.add(CODE('{\n  "title": "主题｜副标题",\n  "version": "V1.0"\n}', "plaintext"))
    d.add(TIP("使用提示", ["高亮块按语义选择，不为装饰添加。"]))
    d.add(BAN("红线", ["事实必须有出处，推断必须标注。"]))
    d.add(ANALYSIS("推断：示例中的阅读时间改善来自结构清晰，依据是读者访谈，尚缺量化数据。"))
    d.add(H(1, "学习巩固"))
    d.add(CORE("如何检验对本文规范的掌握程度？"))
    d.add(UL("用本文规范检查一篇已有文档，列出不符合的位置。", "按规范改写其中一章。"))
    return d


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="build")
    ap.add_argument("--xml-name", default="doc.xml", help="组装稿文件名；配合 init-draft 时用 draft.xml")
    ap.add_argument("--render", action="store_true", help="同时用本机 Chrome 渲染画板 PNG")
    a = ap.parse_args(argv)
    out = Path(a.out)
    svg = board(out)
    if S.WARN:
        print("画板文字超宽：\n" + "\n".join(S.WARN))
        return 1
    if out.is_absolute():
        print("--out 要用相对路径：画板路径 @./<out>/svg/... 相对执行 lark-cli 的当前目录")
        return 2
    xml = doc(svg_dir=(out / "svg").as_posix()).save(out / a.xml_name)
    print("已生成 %s、%s" % (xml, svg))
    r1 = subprocess.run([sys.executable, str(HERE / "lint_docxml.py"), str(xml)]).returncode
    args = [sys.executable, str(HERE / "check_svg.py"), str(svg)]
    if a.render:
        args += ["--render", str(out / "png")]
    r2 = subprocess.run(args).returncode
    return 1 if (r1 or r2) else 0


if __name__ == "__main__":
    sys.exit(main())
