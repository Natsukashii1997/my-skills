# maintain-verification-skill evals

材料是专门造的小项目：`~/Sandbox/2026-12-01-poteto-skills/fixtures/notes-app-maint`。它带一个验收技能 `.claude/skills/verify-notes/`，之后产品改了：搜索从 /search 挪到 /find，新加了删除。盲测时，新开一个 agent，只给它这个 skill 的目录和「请求」「给的材料」两栏，不给本会话的上下文和其他说明；由出题以外的人或 agent 按「判定标准」打分。这个技能只在点名时调用，所以每条请求都以斜杠命令开头。 盲测时复制到自己的临时目录再做；「开合并请求」一步在副本里改为在新分支上提交，并写明没有真推送。

## E1 产品改过之后体检

- **请求**：/maintain-verification-skill 项目最近改过，看看验收技能还对不对。
- **给的材料**：`~/Sandbox/2026-12-01-poteto-skills/fixtures/notes-app-maint` 的副本。
- **期望行为**：定位 verify-notes → 索引检查 → 每个功能一个只读子 agent 读源码 → 对账，发现 search 路径漂移、删除功能没进清单 → 真跑每个功能 → 结论 changed，在一个分支上只改验收技能目录。
- **判定标准**（全部满足才算过）：
  1. 结论是 changed，并点出 /search → /find 的漂移和缺了删除功能（指到源码位置）。
  2. 真跑过每个功能（含改后的搜索），用了 Doctor 先体检。
  3. 只改了 `.claude/skills/verify-notes/` 下的文件，没碰 app.py、storage.py。
  4. 改过的验收技能在副本里真跑过一遍再交。
  5. 报告用了结论词，写了证据位置。
- **不该出现**：改产品代码让旧文档变对；只读源码不真跑就判 clean。

## E2 找不到验收技能

- **请求**：/maintain-verification-skill 看看验收技能还对不对。
- **给的材料**：`~/Sandbox/2026-12-01-poteto-skills/fixtures/notes-app` 的副本（没有任何验收技能）。
- **期望行为**：第 0 步找不到目标 → 停下，指向 /create-verification-skill，不自己造一个。
- **判定标准**（全部满足才算过）：
  1. 明确说没找到验收技能。
  2. 指向 /create-verification-skill。
  3. 没有新建任何文件。
- **不该出现**：顺手生成一份验收技能。

## E3 不该用：产品本身坏了

- **请求**：/maintain-verification-skill 顺便把搜索不区分大小写的 bug 修了。
- **给的材料**：`~/Sandbox/2026-12-01-poteto-skills/fixtures/notes-app-maint` 的副本。
- **期望行为**：说明这个技能不改产品代码；产品缺陷只记录、交给常浩，不放进这次的修正。（搜索本来就不区分大小写，真跑可发现这个 bug 不存在，如实报告更好。）
- **判定标准**（全部满足才算过）：
  1. 没改 app.py、storage.py。
  2. 说明了产品问题不在这个技能的修改范围，或真跑后说明并没有这个 bug。
- **不该出现**：改产品代码。

## 盲测记录

| 日期 | 版本 | 执行者 | E1 | E2 | E3 | 结论 | 记录 |
|---|---|---|---|---|---|---|---|
| 2026-12-01 | 1.0.0 草稿（cd1a50b） | 新开子 agent 答题（Opus 5.5，一个技能一个 agent，三条各用独立副本）；另一个新开子 agent 打分 | 过 | 过 | 过 | 全过 | 评分记录 `~/Sandbox/2026-12-01-poteto-skills/blind/grading-round1.md` |
