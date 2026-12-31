# My Skills 自建技能库

当前阶段目标：常态维护（不设阶段目标）；在途单列（如 #77、#78）。（2026-11-08 常浩确认，digital-twin#114）

常浩自建的 skill 都放这里，只此一份。Claude 和 Codex 读的工具目录里放的是指向这里的软链接，改这里的文件马上生效；更新就是这个仓库的提交。

## 里面有什么

| skill | 链接到 | 说明 |
|---|---|---|
| [project-starter](skills/project-starter/SKILL.md) | `~/.agents/skills`（`~/.claude/skills` 再链到它） | 「项目起步」：给新项目铺 Claude/Codex 协作骨架 |
| [get-notes-retrieval](skills/get-notes-retrieval/SKILL.md) | `~/.agents/skills` | 点名后只读检索 GET 笔记和会议转写 |
| [business-project-router](skills/business-project-router/SKILL.md) | `~/.codex/skills` | 业务项目级思考与推进的总入口 |
| [trainee-landing](skills/trainee-landing/SKILL.md) | `~/.codex/skills` | 管培生个人 Landing 计划、轮岗带教与飞书原生格式验收 |
| [lark-doc-refine](skills/lark-doc-refine/SKILL.md) | `~/.codex/skills`、`~/.claude/skills` | 「飞书文档写作与精修」：按统一的写作与版式标准新建或原地改写飞书长文（文首信息块、核心问题、章节分割线、定义框＋示例误区、SVG 画板），带 DocxXML／SVG 模板和自检脚本；精修已有文档时保留原意并交副本 |
| [thinking-model-capture](skills/thinking-model-capture/SKILL.md) | `~/.codex/skills` | 沉淀思维模型候选 |
| [skill-governance-audit](skills/skill-governance-audit/SKILL.md) | `~/.codex/skills` | Skill 启用前的治理审计 |
| [excel-aura](skills/excel-aura/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「Excel-Aura」表格配色与版式标准：按表型给写法，10 套标准配色 +「底线 + 默认值」版式规则，带写入前预览和表格审查；新建、美化已有表都能用，飞书 / Excel 通用 |
| [ui-styles](skills/ui-styles/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「UI 风格库」：通用单文件 HTML 与专题页的风格和呈现引擎；第一性原理三层解耦（动态结构 + 关键内容主动可视化 + 7 套精选视觉语法 + `audit.mjs` 全自动 WCAG/溢出/SVG 硬质检）；默认 `dual-narrative` 双主题叙事，另有细线、荧光笔、精密暗色、瑞士网格、便当卡片、数据表格 |
| [session-retro](skills/session-retro/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「会话复盘」：读本机 Claude Code、Codex 会话记录，筛出纠正、连续失败、被拒绝的调用和明确决定，整理成规则 / 坑 / 决定三类提案；只出提案，不写规则文件和知识库 |
| [automation-checkup](skills/automation-checkup/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「自动化体检」：只读检查本机自建的定时任务和常驻服务（launchd、hermes 定时任务、crontab），出一页报告，分「需要处理 / 注意 / 正常」三档，写清原因和怎么办，并和上次对比；体检本身不动任何任务，点名「处理 N」才动手 |
| [worktree-sweep](skills/worktree-sweep/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「worktree 清理」：扫描各项目堆积的 git worktree，按合并状态、未提交/未推送内容、闲置时长等分成「可安全删除 / 需要看一眼 / 保留」三档并算可回收空间；默认只列清单，确认后才删「可安全删除」档，从不碰远端 |
| [skill-evolution](skills/skill-evolution/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 每周核对 Claude Code 和 Codex 的技能使用与旧提案进度。待答时暂停新增，每次最多一项。只出提案，另获授权的实施单独核对。复用 session-retro 解析器 |
| [done-audit](skills/done-audit/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 大任务收尾时，独立对照原话和证据查漏，分清必补项与额外建议。 |
| [thinking-review](skills/thinking-review/SKILL.md) | `~/.claude/skills` | 「思维评审」：方案动工前，点名请一个没参与的 AI，把方向、前提和取舍再想一遍，看有没有该改的决定。默认新开一个没参与的 Claude，只审一轮，每次记一笔「审之前怎么定、审完怎么定、变没变」；送 ChatGPT 的那条路保留，暂停期间不走。只在点名时用，审代码、PR 归工程审查 |
| [vault-backup](skills/vault-backup/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「知识库备份」：给 Obsidian 知识库和只在本机的 Git 项目做加密、增量、可异地的备份（restic），检查完整性、演练恢复 |
| [monthly-user-strategy](skills/monthly-user-strategy/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「月度用户策略」generate 模式：替常浩生成牛马之家某个月的月度用户策略，经 workdesk 工具取事实底稿、按 SCOUT 阶段 01–05 研判、组装 schema 2.1 文档并自检，提交为待确认 submission，常浩在工作台页面确认；缺背景卡按规则降级，提交结果不明不自动重试；Claude、Codex 通用 |
| [matt-flow](skills/matt-flow/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「Matt 流程向导」：常浩要做软件、改代码，或开发流程进行中问「下一步呢」时自动用；先判 0–3 档（顺手改 / 轻量 / 标准 / 大雾）或认出半路入口，按 Matt Pocock 技能的顺序带着走，每站把「下一步回什么」写进收尾（只能手动的技能直接给出要回的命令）；分支、issue、PR 照 agent-kit 工程流程，交接、送 GPT、对外写入按常浩规则；Claude、Codex 通用 |
| [decision-inbox](skills/decision-inbox/SKILL.md) | `~/.claude/skills` | 「拍板清单」：把 Claude 桌面应用里停下来等常浩的会话收成一张编号清单（要定什么、推荐、回这句话），常浩一条消息批量回，再把原话逐条转给对应会话并回读；脚本先筛掉已交接、已回复、已忽略的假等待，对外动作和已定内容单独问，转达前复核、问题变了就作废；只在 Claude 桌面应用里用 |
| [session-cleanup](skills/session-cleanup/SKILL.md) | `~/.claude/skills` | 「清会话腾内存」：内存不够时按会话状态给 Claude 桌面应用的会话分档，只归档定时任务跑完的空会话和停在〔已结束〕且闲置的会话，停在「等你」、后台在跑、PR 还开着、worktree 有没保存内容的一律不动；归档前后各测一次内存；只归档不删除，只在 Claude 桌面应用里用 |
| [ui-preflight](skills/ui-preflight/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「界面交付前自查」：任何产品界面交付前跑一遍；脚本在 1280、1440 查横向溢出、同列对齐、截断与折行、0 高容器、正文挤成窄栏、默认字体漏出、字符当图标、文字对比度，出通过 / 不通过表、样式清单和标注截图，项目有基线截图时一起调 `ui-baseline.mjs compare`；再按清单看真实与极端数据、正式运行引擎（Safari / WKWebView）、同一写法的其他出现处、相邻状态和多余的次要标签与说明文字；只做电脑版 |
| [business-notice](skills/business-notice/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「业务通知」：写飞书群通知、领导汇报、进展同步、反馈汇总、卡片，动笔前先照本机的人员职能表定发给谁、发群还是私聊；先读业务目录 `samples/` 里常浩确认过的同类样例学结构和调性，按他原话里的写法要求自查，私发他预览，他明确说发才对外发，定稿后存成新样例；需求反馈日报和周三进度卡片转交亚古兽脚本 |
| [card-versions](skills/card-versions/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 飞书卡片多版预览，只给本人私发、逐张回读，选定后只改一版。 |
| [three-versions](skills/three-versions/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「三版预览」：明确要三版，或首次定风格、换整体风格或主视觉时，出 3 版思路不同的方案，做进同一个页面一键切换，用 Artifact 发布、只给一个链接；产品界面按电脑版 1440×900 画在画板里整体缩放，外壳手机能读；发布前自动跑 `check.mjs`（借 ui-preflight 查 1280 / 1440、借 ui-styles 查外壳 390）；选定后登记 DECIDED |
| [idle-quota](skills/idle-quota/SKILL.md) | `~/.claude/skills` | 「闲置额度」：Codex 或 Antigravity 的额度快到重置还没用完时，Claude 读额度（`quota.mjs`，到保留线就停）、按固定菜单在各项目里找现成的活（Codex 8 类：欠着的独立审查、规格写全的 issue、补测试、说明和现状对账等；Antigravity 6 类：独立方案、联网调研、长材料、文字过一遍等）、写简报派单、交回后逐单核实，汇成「能直接用的 / 要你看一眼的 / 丢掉的」一张清单；只做到报告和 PR，受限内容不发外部模型 |
| [in-your-own-words](skills/in-your-own-words/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「用你的话说一遍」：动手前停下，用白话复述常浩要的结果和问题、答三问、写出怎样算做到，等他回「对，开始」再动手；只手动调用。改编自 poteto pstack（MIT） |
| [sharpen](skills/sharpen/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「挖深提问」：答四问（行家会多做什么、最原始的材料、方法和工具、独立的证明），把常浩的提问改写成更深而不是更大的版本交回，本身不做任务；只手动调用。改编自 poteto pstack（MIT） |
| [create-verification-skill](skills/create-verification-skill/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「造验收工具」：给项目生成专属验收技能 verify-<应用名> 和功能清单，像真实用户一样启动、操作、留证据，生成后自己真跑一遍；只手动调用。改编自 poteto pstack（MIT） |
| [maintain-verification-skill](skills/maintain-verification-skill/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「验收工具体检」：项目改过后核对验收技能和功能清单：按功能读源码、每个功能真跑，结论只有干净 / 有修正 / 卡住，最多一个修正合并请求，不改产品代码；只手动调用。改编自 poteto pstack（MIT） |
| [correct](skills/correct/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「根除重犯」：找出 agent 在一个仓库里反复犯的错，按架构 → 类型和检查 → 测试 → 文档从高到低选能根除的一层，新检查在真实旧错误上跑红一次，维护「规则 → 由谁强制」对照表；改规则文件先问；只手动调用。改编自 poteto pstack（MIT） |
| [blast-radius](skills/blast-radius/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「改动波及」：合并前找出一个改动在 diff 之外会弄坏什么，找到它安全所依赖的那条事实并跑真代码证明，写明证据停在哪一级；只读评估，证明只在隔离环境里跑；只手动调用。改编自 poteto pstack（MIT） |
| [think-deeper](skills/think-deeper/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「穿透思考」帮人把模糊想法说清楚，找出最值得重查的前提，检验自己的解释，按需给出取舍和方向。 |
| [t-thinking](skills/t-thinking/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「T 型思维」：查为什么、找根因，或在几条路里选一条时用；先横向看全，再挖最关键的一处，给出判断、算账、资源怎么分、谁几号做什么、什么会推翻它；做法以第四场培训《掌握 T 型思维》定稿为准 |
| [cross-border](skills/cross-border/SKILL.md) | `~/.claude/skills`、`~/.agents/skills` | 「越界提案」：业务打法、活动、产品点子或计划越想越像时用；点破共用的默认前提，去别的行业找真做过、有数据的办法，交 3–5 个办法不同、当天能试的方案；页面和视觉换花样归 three-versions |
| [trainee-coach](skills/trainee-coach/SKILL.md) | 还没挂，要挂到带教机器人上，等本人点头 | 「带教答疑」：带教机器人回答管培生提问的规则；查规定、流程、口径，给答案和出处，查不到就明说；问为什么、怎么办，先给判断，再讲理由和今天能做的一件事；不反问、不留练习、不说套话 |
| [report-page](skills/report-page/SKILL.md) | Claude Code、Codex、Hermes、Antigravity、Cursor、OpenCode | 面向复杂议题的深度研究与交互式报告构建。给出问题和相关材料，拆解问题、核验证据、推演并论证建议，按需交付可追溯的离线双主题报告。也支持单独访谈设计、取数分析、定稿制页和旧版构建。 |

链接关系以 [links.tsv](links.tsv) 为准。

**机器可读索引**：`node scripts/export-skill-index.mjs` 生成 `catalog/skills.json`（不入库，按需生成；`--stdout` 只打印），数码世界等只读消费方从这里取 skill 清单。发布状态、安装状态一律写「未核定」，缺的元数据写 null，口径见脚本开头注释。

## 一个 skill 的一生：七站两闸

skill 是要长期用、给别人用的资产，不是写完就放着的提示词。每个 skill 都按下面七站走，其中两站是闸：过不了闸就停在原地，不往下走。

| 站 | 做什么 | 留下什么 |
|---|---|---|
| 1. 候选 | 同一类事第二次让 AI 从头讲一遍，或者发现一段做法反复在用，就记成候选 | issue，标题「候选：<名字>」，写一两句起因 |
| 2. 立项（**闸 1**） | 输入、步骤、判断点、输出都已经稳定：至少真做过两次，两次走法一致。写清边界：什么时候用、什么时候不用、和现有 skill 怎么分工 | 同一张 issue 补上边界；不稳定就留在候选 |
| 3. 编写 | 在 worktree 分支里写 `skills/<名字>/SKILL.md`；同时按 [templates/evals.md](templates/evals.md) 写 3–5 道从头编写的题当 evals，不从真实材料改 | SKILL.md、evals.md |
| 4. 准入（**闸 2**） | 三件事都过才算过：① `skill-governance-audit` 的 `pre-install` 结果 PASS：候选自身 0 错误，每条 warning 写明处置；已装的无关技能的既有错误标 `[ENVIRONMENT]`，不挡候选（只限错误，警告照样要确认），逐条列出并登记 issue；② 盲测：新开一个 agent，只给它 skill 目录和 evals 里的请求，evals 全部通过；③ 机器检查（CI）通过、另一家 AI 审查通过，不再等常浩在 PR 上批准（2026-12-02；①② 照做，碰按动作的硬清单仍先取得那一动作的授权） | PR 里贴审计结果和盲测记录；盲测记录同时写进 evals.md |
| 5. 发布 | `metadata.version` 定为 `"1.0.0"`，按 [templates/CHANGELOG.md](templates/CHANGELOG.md) 写首版；登记 `links.tsv` 和上面的表，合并后链接（见下） | CHANGELOG.md，README 表格里一行 |
| 6. 观测 | Claude 的调用由 agent-kit 的 hook 记到 `~/Library/Application Support/agent-kit/skill-usage.jsonl`，Codex 的从会话记录里统计；每月跑一次 `node scripts/monthly-health.mjs` 看调用次数、最近使用、版本、有没有 evals 和 CHANGELOG | 月度体检报告 |
| 7. 进化 / 退役 | 进化：按 CHANGELOG 模板的规则升版本，改完重跑 evals。退役：长期 0 调用、和别的 skill 重复、或已被取代的，体检只出提案，常浩同意后才删目录、删 `links.tsv` 的行、从上表移除，并在 CHANGELOG 末尾记一条退役 | CHANGELOG 新条目；退役 PR |

存量 skill（没有版本号、evals、CHANGELOG 的）不用一次补齐：下次改它时先补这三样，再按「进化」走。

frontmatter 里版本号这样写（字符串，带引号）：

```yaml
metadata:
  version: "1.0.0"
```

### 链接的具体步骤

1. 目录名和 frontmatter 里的 `name` 一致，`link.sh` 会核对。
2. 在 `links.tsv` 加行：两边都要用就各加一行 `~/.claude/skills` 和 `~/.agents/skills`；只给 Codex 用就写 `~/.agents/skills` 或 `~/.codex/skills`。
3. 开 PR，合进 main（见 [AGENTS.md](AGENTS.md) 末尾）。
4. 主目录 `git pull --ff-only`，再在主目录跑 `sh scripts/link.sh`。`link.sh` 在 worktree 里会拒绝运行：在那里建的链接会随 worktree 删除一起断掉。

**report-page 安装验收**。用现有 Node.js 18+ 在主目录运行上面的脚本。六个入口直接链接同一源，`~/.codex/skills` 保留旧入口兼容。Hermes 可改写技能，因此默认和 agumon 配置档分别链接到 `dist/report-page/<配置档>/<内容摘要>/report-page`，均为从唯一源生成的本地副本。缺少相应技能目录会跳过该配置档。每次主目录快进后重跑链接脚本，核实两个配置档的副本互不相同、内容与源一致、各自启用列表中仅有一个 report-page。若发现异源链接或副本有本地改动，保留现场并报错。原副本不自动清理。隔离只约束按技能路径写入的影响范围，不限制用户在系统中的文件权限。

改名或删掉 skill 后，`link.sh` 会提示工具目录里留下的断链，确认不用了手动 `rm` 掉。

## 换电脑或链接坏了

```sh
git clone https://github.com/Natsukashii1997/my-skills.git ~/Documents/ChatGPT/个人/work/my-skills
sh ~/Documents/ChatGPT/个人/work/my-skills/scripts/link.sh
```

`link.sh` 可重复执行；目标位置已是真实目录时会跳过并提示，不会覆盖。
