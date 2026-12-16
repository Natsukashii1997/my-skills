# 给 Codex 的审核提示词：全局规则、协作底座、机器执行层、进化循环

把分隔线以下整段发给本机的 Codex。

---

你要审核常浩个人使用 AI（Claude Code、Codex、Hermes）的底层规则和机制。它决定每个会话里 AI 怎么干活、什么时候停、怎么验收，以及这套规则自己怎么变好。请你独立判断哪里有效、哪里是负担、哪里已经和现状对不上，给出可以直接执行的改进提案。

审核范围是四块，其中第四块「进化循环」是重点，篇幅和精力请向它倾斜。

工作目录根：`~/Documents/ChatGPT/个人/work/`（下面写作 `work/`）。状态目录：`~/Library/Application Support/agent-kit/`（下面写作「状态目录」）。

## 分两个阶段

**第一阶段：审核，只读。** 不改任何文件，不安装，不提交，不推送，不合并，不发消息，不启停任何定时任务。产出一份报告，写到 `~/Sandbox/2026-12-12-ai-base-review/报告.md`（目录没有就建）。

**第二阶段：把好用的钩子补到 Codex 这边。** 常浩的原话是「如果好用的话，它也加上」。做法：

- 只补第一阶段里你判定「好用，且 Codex 当前版本的钩子机制真能支持」的那几个。每个都要有运行记录里的数字作依据。
- 改动在 `work/agent-kit` 里做：从 `origin/main` 拉 worktree 分支，改 `tools/install.mjs` 的 Codex 部分和相关配置，补测试，跑 `node --test tests/*.test.mjs` 全过，开 PR。照 `work/agent-kit/工程流程.md` 走。
- 不自己合并，不在合并前运行 `node tools/install.mjs --only codex --apply`。安装器本来就只允许从已合并的 main 安装。
- 不改两份全局规则的正文，不改 Claude 侧已装的钩子。
- 判定不该补的，在报告里写明原因，不做。

第一阶段报告写完先交回，再做第二阶段。

通用约束：不读、不打印任何凭据文件（`auth.json`、`.credentials.json`、`.env`、令牌）。Obsidian Vault 里只读下面点名的两个文件。会话记录里的内容不出本机。全部用简体中文。读者是项目负责人，不是工程师：讲对效果、成本、风险的影响，不用技术缩写和黑话。

## 第一块：全局规则

每个会话都会加载，最要紧。

- `~/.claude/CLAUDE.md`（140 行）：Claude 的装机版。
- `~/.codex/AGENTS.md`（186 行）：Codex 的装机版。
- `work/agent-kit/global/`：两份的源头。`shared/` 是共用段落，`claude/`、`codex/` 是各自的骨架，`来由.md` 写每一节为什么这样定，`shared/replace.json` 是两边措辞替换表。装机版由 `work/agent-kit/tools/global-instructions.mjs` 拼装。
- `~/.claude/output-styles/roast.md`：Claude 当前的说话方式。
- `~/Documents/Obsidian Vault/AGENTS.md` 和 `~/Documents/Obsidian Vault/个人上下文/当前人机协作偏好.md`：全局规则声明的共用出处。
- `work/agent-kit/docs/history/全局规则消融-2026-12-12.md`：最近一次瘦身的记录。

要回答：

1. 哪些条款互相矛盾、重复、含糊到执行不了？
2. 哪些条款只进了一边，而本该两边都有？哪些引用指向不存在的章节或文件？
3. 每轮固定要做的动作（复述、三问、收尾三项、按钮框、会话命名和归组）占掉多少篇幅和注意力，各自换来了什么？哪些可以并掉或改成按需？

## 第二块：agent-kit 协作底座

- `work/agent-kit/README.md`、`AGENTS.md`（含「规则 → 由谁强制」对照表）、`CURRENT.md`。
- `work/agent-kit/LESSONS.md`（689 行，全局坑 G-01 到 G-52，每条带「触发」「升级」行）。
- `work/agent-kit/工程流程.md`。
- `work/agent-kit/docs/`：`授权分级.md`、`主线清单.md`、`子agent须知.md`、`AI接入规范.md`、`Codex思维方法.md`、`DECIDED.md`。
- `work/agent-kit/协同/`：`审查契约.md`、`routing.md`、`agent-profile.md`、`runs.md`。

要回答：

1. 对照表里标「只靠文字」的规则，哪些被反复违反、该升级成机器检查？
2. 52 条全局坑里，哪些长期没被碰到、可以关闭或归档？哪些触发词太宽在误报？用状态目录的 `lessons-hits.jsonl` 给数字。
3. 这些文档之间有没有同一件事写了两处、说法不一致的？

## 第三块：机器执行层（Claude 侧 14 组钩子）

要读：

- 说明：`work/agent-kit/docs/机器执行层.md`（444 行）。
- 脚本：`work/agent-kit/hooks/` 和 `work/agent-kit/git-hooks/`。
- 实际生效的配置：`~/.claude/settings.json` 的 hooks 和 permissions 两段；`~/.codex/hooks.json`；`~/.codex/rules/agent-kit.rules`。
- 测试：`work/agent-kit/tests/`。
- 自检：在 `work/agent-kit` 里运行 `node tools/doctor.mjs`（只读）。

Claude 侧 agent-kit 装的 14 组，按时刻分：

| 时刻 | 钩子 | 作用 | 运行记录（状态目录） |
|---|---|---|---|
| 执行命令或改文件前 | guard-git | 拦强推主干、跳过仓库钩子、分支夹带未推提交 | 无单独记录，看测试和自检 |
| 同上 | lessons-remind | 按关键词提醒全局坑 | `lessons-hits.jsonl`（12870 行） |
| 同上 | thinking-review-nudge | 提醒该不该送思维评审 | `thinking-review-nudges.jsonl`（16525 行） |
| 同上 | bash-precheck | 命令预检 | `bash-precheck-hits.jsonl`（109 行） |
| 同上（所有工具） | retry-brake | 同一操作连续失败时刹车 | `retry-brake.jsonl`（4 行） |
| 工具调用后 | skill-usage | 记录技能调用 | `skill-usage.jsonl`（362 行） |
| 工具调用后、发消息时 | context-handoff | 上下文到 50%、70% 提醒交接 | `context-handoff/state/` |
| 发消息时 | thinking-review-nudge | 同上 | 同上 |
| 发消息时、会话启动时 | session-organize-once | 首轮自动命名和归组 | `session-organize-once/state/` |
| 发消息时、收尾时 | restate-guard | 检查先复述再动手 | `restate-guard.jsonl`（451 行） |
| 收尾时 | wrapup-guard | 检查收尾三项和按钮框 | `wrapup-guard.jsonl`（3911 行） |

Codex 侧目前只有 guard-git、lessons-remind 两个，外加自己的会话命名和归组。

要回答：

1. 逐个钩子给结论：它挡住了多少真问题、制造了多少无效打断？数字从运行记录里统计，写明统计口径和时间范围。
2. 逐个钩子给三选一的判定：留着并补到 Codex、留着但只适合 Claude、建议撤掉或收窄。补到 Codex 的要先核实你当前版本的钩子机制支持哪些时刻、能不能拦截、能不能附加提示，以实测为准，不以文档为准。
3. 已知漏洞（`机器执行层.md` 自己列了一批）里，哪些风险高到该补？

## 第四块：进化循环（重点）

这套底座设计了几条「自己复盘、自己提改进」的回路。请查清每一条是不是真的闭环：有没有按时跑、产出有没有人批、批了有没有落地、落地后有没有回头量效果。

各回路和我今天（2026-12-12）查到的现状，请独立核实：

1. **每周 skill 进化**
   - 定义：技能 `work/my-skills/skills/skill-evolution/`；定时任务 `~/.claude/scheduled-tasks/skill-evolution-weekly/SKILL.md`，每周一 10:30，当前启用，下次 12-14。
   - 产出：`~/skill-evolution/` 下三期提案（11-16 周 5 条、11-23 周 2 条、11-30 周 0 条）和 `decisions.md`。
   - 现状：前两期的 7 条都有批复记录，其中 4 条已落地。但 11-28 批了「做」的两项（my-skills#147 完成度复评、#148 飞书卡片几版预览）到今天仍是开着的任务，没有对应改动；最新一期提案自己写着 #147 对应的追问一周内又出现至少 9 次。`decisions.md` 最后一条停在 11-30。
2. **agent-kit 每周汇总**
   - 定义：`work/agent-kit/tools/weekly-review.mjs`，把自检、坑提醒次数、再犯、等批的提升、建议删并项、停等统计汇成一份材料；自己不带调度。
   - 现状：状态目录 `weekly/` 下只有 11-20、11-26 两份完整汇总，之后两周多没有新的。Hermes 每周一 10:00 的「待决提案」任务仍在调用它的机器可读输出，最近一次 12-07。
3. **牛马之家每周整理**
   - 定义：`~/.claude/scheduled-tasks/niuma-weekly-review/SKILL.md`，每周五 18:00，当前启用。
   - 现状：最后一次成功运行是 10-30。12-11 那次启动失败，原因记为找不到文件夹。证据目录 `~/Library/Application Support/NiumaHome/evidence/weekly-review/` 最新一份也是 10-30。也就是说这条回路已经断了六周。
4. **待决提案收口**
   - 定义：`work/agent-kit/工程流程.md` 第 8 节第 2 条规定提案 7 天内要有结论；Hermes 每周一打包发卡片（`~/.hermes/cron/jobs.json` 里的「待决提案」，脚本在 `work/digital-twin/hermes/scripts/`）。
   - 现状：推荐文件 `~/Library/Application Support/DigitalTwin/proposals/` 最新是 12-07。常浩有没有回、回了之后有没有写回各提案文件，我没查。
5. **skill 月度体检**：Hermes 每月 1 号运行 `work/my-skills/scripts/monthly-health.mjs`，最近一次 12-01，报了多个技能 30 天 0 调用。之后有没有据此退役或修改，我没查。
6. **会话复盘**：技能 `work/my-skills/skills/session-retro/`，手动触发，没有固定节奏。
7. **坑的三级升级**：项目坑 → 全局坑 → 机器检查，规则在 `LESSONS.md` 开头「怎么升级」。
8. **效果复量**：两个一次性定时任务，12-17 复量停等和返工，12-22 复量被纠正率（`~/.claude/scheduled-tasks/` 下 `remeasure-wait-and-rework`、`claude-correction-rate-recheck`）。后者的任务说明里记着基线：强纠正率从每百条 0.7～1.5 升到 12-01 那周的 3.9。

要回答：

1. 画出每条回路的完整路径：谁触发、读什么、产出放哪、谁批、谁落地、谁回头量。标出每条回路实际断在哪一环，附证据。
2. 提案的转化情况：三期 skill 进化提案加上能找到的每周整理提案，一共提了多少条、批了多少、落地多少、落地后被证明有用的有多少。批了没做的，卡在哪。
3. 这些回路之间有多少重复劳动：skill 进化、会话复盘、每周汇总、月度体检、待决提案读的是不是同一批会话记录，结论有没有互相打架或重复提。能不能合成一条。
4. 进化的方向对不对：这些回路产出的主要是「再加一条规则、再加一个技能、再加一个钩子」，还是也在删？对照 `work/agent-kit/tools/bloat.mjs` 和 12-12 的消融记录，判断这套底座是在变精还是在变胖。
5. 进化有没有效果指标：除了被纠正率和停等次数，还有什么能证明规则改了之后 AI 干活真的变好了？现有指标的口径可靠吗（例如关键词判定纠正）？
6. 12-01 那周强纠正率升到 3.9，从同期的规则和钩子改动记录里能不能找到原因？
7. 给出你认为该有的最小进化循环：留哪几环、多久一次、每次最多占常浩几分钟、什么情况下自动落地不用他批。

## 我已经查到的其他线索，请独立核实，不要直接采信

- Claude 的全局规则没有第 13 节，「三问」的定义只在 Codex 那份里（来自 `global/shared/first-principles.md`）；但 Claude 的规则正文、`roast.md`、`in-your-own-words` 技能都在引用它。
- `doctor` 报：trainee-hub 有 46 处检出的仓库钩子不生效；4 个仓库线上检查用的规则版本和本机不一致。
- `doctor` 报近 7 天思维评审钩子提醒了 1 个会话，提醒后调用思维评审 0 次；而它的记录文件有 16525 行。
- `my-skills` 主目录本地比远端多 2 个没推的提交。

## 报告怎么写

1. 开头一段总评：这套底座现在是帮忙多还是添乱多，凭什么这么说。
2. 四块各一节，其中进化循环一节放最前、写最细。
3. 每个问题写：现象、证据（文件和行号，或命令输出，或记录里的次数）、对常浩的实际影响、建议怎么改、涉及哪些文件、风险。
4. 证据分级：每条标明是「读文件看到」「跑命令得到」「统计记录得到」还是「推断」。推断要写缺什么证据。没查的不写成结论。
5. 单列三节：「建议删掉或合并的」「建议从文字升级为机器检查的」「不建议动的，以及为什么」。
6. 钩子判定表：14 组逐个一行，写判定、依据的数字、补到 Codex 的可行性。
7. 最后给先后顺序：先做哪三件，各自多大工作量。

涉及常浩已经定稿的内容（各 `DECIDED.md` 里登记的、规则里写着「我定」「写死」的），只指出问题和建议，并标注「已定内容，需单独确认」，不要当成可以直接改的。
