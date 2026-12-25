# excel-aura 修订记录

版本号写在 SKILL.md frontmatter 的 `metadata.version`，和这里最上面一条一致。升版本的规则见仓库 `templates/CHANGELOG.md`：改措辞升修订号，加步骤或判断点升次版本，改触发范围、输入或产出格式升主版本。改了 `scripts/aura.py` 的，除了重跑 [evals.md](evals.md)，还要用 `scripts/demo.py` 的 layout 跑一遍 `feishu`，和改前的产出对比。

## 1.1.0 - 2026-12-25

- `scripts/aura.py` 出预览图不再启动正式版 Chrome，改用 Playwright 的 `chrome-headless-shell`，`CHROME_BIN` 可指定别的浏览器。此前后台截图会被 macOS 登记成用户在用的 Chrome，它退出时用户点 Chrome 会弹「已不能再打开」（#284）。本机没有时先运行 `npx playwright install chromium-headless-shell`，否则和以前一样只生成 HTML。表格产出不变。

## 1.0.2 - 2026-12-22

- `scripts/aura.py` 截图时启动无头 Chrome 加 `--use-mock-keychain --password-store=basic`，不再访问 macOS 钥匙串，避免在临时 HOME 下弹出「找不到钥匙串」系统对话框（#222）。表格产出不变。

## 1.0.1 - 2026-12-13

精简选用简介，明确适用场景与排除条件。补充选用盲测，见 [evals.md](evals.md)（#219）。

## 1.0.0 - 2026-11-07

首次通过准入（闸 2）：`skill-governance-audit` pre-install 0 错误（1 条 warning `RISK_SIGNAL_EXTERNAL_WRITE` 已确认：只写用户指定的输出文件和预览图）；0.4.0 第 2 轮盲测 3 条全过（记录见 [evals.md](evals.md)）；第三件由常浩在 PR 上批准，批准后才合并。

- 内容与 0.4.0 第 2 轮盲测时的版本相同，只改了版本号。
- 留给下一版的 2 个临界点和 3 个小问题见 evals.md「0.4.0 第 2 轮」。

## 0.4.0 - 2026-11-07

补第一轮盲测暴露的 5 个缺口（#61）。判定标准的修订在跑第二轮之前单独提交（0081a2f）。

- 新增：`preview --cells`、`audit` 和 `--before` 直接读本地 `.xlsx`：值、公式、样式、合并、隐藏行列、行高列宽一次读出，不用自己转 cells.json，也不用 `--info`。`audit` 加 `--sheet`。
- 新增：`reset` 可以写一组范围。原来写单个字符串的不变，demo 的 `feishu` 产出和改前逐字节一致。
- 改：隐藏格子里的旧样式也要洗。`reset` 和区块可以跨过隐藏列（只改样式、不设列宽）；隐藏列颜色有业务含义时先问用户。`preview` 在隐藏格子的斜体、删除线没盖到时报风险，盖到了提示写进说明；`audit` 报隐藏格子里的斜体、删除线，也报看得见的删除线。retrofit.md 去掉「拆两份 layout」的做法，补本地 xlsx 的完整命令。
- 改：`preview` 把不换行、靠左、右边是空格子的文字画成溢出；`audit` 估列宽时不再把这类文字算作截断（数字和公式照算）。问题清单里的格子范围上下相邻的会并成一块（如 `C3:C8`）。
- SKILL.md：新增「先看这件事归不归本 skill 管」一节，写明只管样式、不适用时对用户说什么；「最重要的是……」要写进回复；预览说明里色数写具体数字；命令示例补本地 xlsx 的写法。
- 新增 `tests/test_aura.py`（7 条，`python3 -m unittest discover -s skills/excel-aura/tests`）。

## 0.3.0 - 2026-11-07

补齐资产化材料。首次盲测 0/3 过，**还没过闸 2**，所以不定 1.0.0。盲测记录和要补的缺口见 [evals.md](evals.md)。

- 新增：`metadata.version`、本文件和 evals.md（3 条：新建汇总表、美化已有表、只加公式列）。evals 用的原表由 `evals/make_fixture.py` 生成。
- 新增：frontmatter 补 `metadata.governance` 声明（不联网、会写本地文件、无破坏性动作、不需要凭据、依赖 openpyxl），对应 `skill-governance-audit` 原有的 3 条 warning。
- skill 正文和脚本没有改。

## 0.2.2 - 2026-11-05（7789ed3，#24）

只改文档，不改脚本。依据是飞书「美东 美西 加拿大」页美化预览里 Claude、Codex 两版的对比（#11）。

- retrofit.md：隐藏列夹在中间时，`reset` 不跨隐藏列，拆成两份 layout 按顺序写，区块也不跨隐藏列；旧样式必须清掉，底线 6 不降级。
- table-types.md：新增「所有表型通用」两条（同类列对齐统一；列宽按多数格子定，个别长格换行）；交叉表补「格子是日期文本的节点对照表」写法。

## 0.2.1 - 2026-10-27（9e14203，#10）

- `preview` 保留单元格里的换行（原来把 `\n` 渲染成空格）。
- `audit` 按最长一行估列宽（原来把多行内容当一整行估，9 条说明估成约 4212px）。

## 0.2.0 - 2026-10-27（ea05569，#8）

- SKILL.md 重写：动手前先想读者、表型、新建还是已有表；6 条底线，加上带「什么时候调」的默认值表；先数要区分的东西，再分配颜色。
- 新增 `references/table-types.md`（10 种表型）和 `references/retrofit.md`（美化已有表的流程、验收清单和坑）。
- aura.py：`reset` 清旧样式、`unmerge`、`density` 疏密档、逐项覆盖行高字号；新增 `preview`（原表样式叠上新样式渲染，查风险）和 `audit`（查残留和不合规，`--before` 核对值和公式）。

## 0.1.1 - 2026-10-27（df53f9b，#6）

- 超过色数时循环取色；并排区块同一行取较高的行高，`row_sizes` 显式值强制覆盖。
- SKILL.md、layout.md 补充：建表不预写内容、限频后按回读续跑、飞书不走 xlsx 导入、状态色不计入色数、列宽估法。

## 0.1.0 - 2026-10-27（be9a788，#4）

新建：10 套标准配色（来自参考表和两套色卡），按色序取前 N 个，支持 1–5 色；`aura.py` 按对比度派生标题带、文字色、边框和斑马纹，输出飞书 `+styles-put` 规格，或给 xlsx 上样式。同一个 PR 里把配色收敛为两个色相家族：正文不铺分类色，状态只用文字色。
