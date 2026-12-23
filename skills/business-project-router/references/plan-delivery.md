# 计划交付：把一句任务、目标和期限拆成待校准的计划

第三环「计划交付分支」的做法。合格标准只有一条：**别人只看这份计划，能指出下一步谁做什么、何时验收、延期最早影响哪里。**

`scripts/plan.mjs` 的路径从本 Skill 目录解析，和当前工作目录无关。需要 Node 18 以上，不联网，不装包。

## 1. 先分流，三选一

| 判为 | 条件 | 产出 |
|---|---|---|
| 临时待办 | 一个人、一步动作，没有要交付的成果，也没有谁要验收。提醒、约人、转发都算 | 一句待办建议：谁、哪天、做什么；原话没说清的直接指出。不写说明书，不拆里程碑 |
| 现有项目子任务 | 成果是某个已有项目里程碑的一部分，验收人和期限跟着那个里程碑走 | 挂靠建议：挂哪个项目、哪个里程碑、新增什么任务 |
| 新项目 | 同时满足：有独立成果；有人要对验收负责；不止一步或不止一人 | 下面第 2 到 7 节的全套 |

拿不准时按更轻的一类处理，并写一句「什么情况下要升级成项目」。分流结论也写进计划源文件（`charter.classification` 加 `triage`），脚本对这两类拒绝导出项目计划。

相对日期要落到具体日子并核对工作日：「明天」落在周末时，指出来，给出下一个工作日。

## 2. 一页说明书

写进 `charter`：业务问题、当前基线、目标、期限、不可动的约束、可动的约束、责任人、利害关系人、这次不做、验收证据。

- 用户没说的不要替他编。问题或基线没给，就写「未知」，说明它影响哪条结论，并登记成一条假设。
- **只问会改变计划的缺口**：答案会改变日期、范围、责任人或验收证据的才问，一次问完，最多 3 个，每个写明「不回答就按什么处理」「会改变什么」。期限缺失必问，因为没有期限排不了期。
- 其余缺口全部写成**未确认假设**：编号、内容、影响哪些条目、不成立会怎样。责任人没指定就用角色占位（设计、审核人），不用真名猜。
- 期限是「几个工作日内」时，从哪天起算写成一条假设。

## 3. 定类型：类型决定必须有哪些门槛，不决定分几段

| 类型 | 必须分开出现的门槛（写在条目的 `gate` 上） |
|---|---|
| 功能型 | `delivery` 交付确认、`launch` 上线、`adoption` 真实使用、`business-acceptance` 业务验收 |
| 指标型 | `metric-definition` 口径定稿、`sample` 样例、`reconciliation` 对账、`variance-explanation` 差异解释、`business-acceptance` 业务验收 |
| 混合 | 两组都要 |

上线不等于有人用，有人用不等于业务验收；口径没定稿不出对账结论。每个门槛要有自己的证据和负责人。确实用不上的门槛，在 `charter.gateWaivers` 写理由，脚本降为提醒。

## 4. 从交付倒排

先写最后验收什么、谁验、凭什么验，再往前推。

**里程碑**（`type: "milestone"`）每个都要写：前置条件 `preconditions`、负责人 `owner`、交付物 `deliverable`、可检验标准 `acceptanceCriteria`（能勾通过或不通过，不是「质量好」）、验收人 `acceptanceBy`。原有的对外承诺日写 `commitDate`。

**任务**（`type: "task"`）挂在里程碑下（`milestoneId`），写负责人、工期 `durationDays`（工作日，整数）、依赖 `dependsOnItems`、类别 `kind`：

| kind | 用途 |
|---|---|
| `work` | 执行 |
| `decision` | 要某人拍板才能往下走的决定 |
| `review` | 审核 |
| `buffer` | 返修余量。每个里程碑至少一条；确实不需要就在里程碑上写 `reworkWaiver` 理由 |
| `acceptance` | 验收。必须依赖它要验的东西 |

几条容易写错的：

- **依赖默认是「前一条做完的第二天才能开始」**。同一天接着做要写 `{ "itemId": "…", "sameDay": true }`。里程碑的 `dependsOnItems` 会被它下面每条任务继承，同样默认隔天；忘了写同日，遇到一周只来一天的人会被整整推后一周。
- **谁哪天有空写在 `people`**：`availableWeekdays`（周一 = 1）、`onlyDates`（只有这几天）、`extraDates`（额外加的日子）、`unavailableDates`。任务要别人到场写 `needs`。
- **一天干不满的任务写 `load`**（0 到 1）。同一个人同一天的 `load` 之和超过 1，脚本会自动往后错开；手工定日期时则报错。
- **工期都是估计**，除非用户给了；给了的写 `durationBasis: "given"`。
- **手工定日期**：`pinned: true` 加 `planStart`、`planEnd`。脚本不改它，只检查它。
- **节假日**写进 `calendar.holidays`。跨法定假日又不知道调休时，按不排工作处理并登记成假设。
- 条目编号（`itemId`）给出后不改、不复用；删掉的编号不再给别的条目。

## 5. 让脚本算，不手算日期

```bash
node scripts/plan.mjs check plan.json
node scripts/plan.mjs render plan.json --out-dir <目录>
```

`check` 排出每条任务的起止日，再检查：依赖成环、前后倒置、落在非工作日或对方没档期的日子、同一人同一天超载、验收排在执行前面、里程碑缺标准或返修余量、类型门槛缺失、假设指向不存在的条目、计划自己写成已确认。有错误就不交稿，先改。

它同时算出：

- 最早完成日，以及能不能排进期限；
- 每条任务的余量，和「晚一天开始会怎样」：自己顺延到哪天、最早波及哪一条、总完成日推后几天、会不会破期限；
- 每个里程碑的最晚决策日；
- 任务前置都好了却在等人的天数（等档期）。

`render` 从同一份源文件写出《项目说明书》和《路线图与任务清单》。人读稿不手写、不手改，要改就改源文件重跑。

## 6. 排不进期限时

不压缩返修余量硬凑。在 `options` 里给齐三类，每个是对源文件的一组改动（`patch`），脚本各自重排：

| kind | 意思 | patch 常用写法 |
|---|---|---|
| `cut-scope` | 缩范围 | `removeItems`，并改相应里程碑的可检验标准；拿掉门槛用 `gateWaivers` |
| `add-resource` | 调资源 | `people` 里加档期或加人，`items` 里改负责人或改成同日衔接 |
| `extend` | 延期 | `setDeadline` |

每个方案必须写 `cost`：用业务话说清放弃了什么、要谁多付出什么、还剩什么风险。脚本算出方案仍然排不进时会提醒，照实写进代价，不删掉它；「这条路走不通」本身就是有用的结论。可以标 `recommended` 并写理由，但选哪个由常浩定。

## 7. 交付

回复按这个顺序：

1. 能不能按期，最早哪天做完；排不进就直接说晚几天、三个方案各到哪天。
2. 下一步谁在哪天前做什么。
3. 最紧的一环在哪，哪条假设错了影响最大。
4. 要常浩回答的问题（最多 3 个）。
5. 说明书和路线图的位置。

说明书、路线图与任务清单是一个待校准的规划包，常浩一次校准。校准前不写「基线」「已定」，不进入执行。

## 8. 改计划

改源文件，`plan.revision` 加一，在 `changeLog` 追加一条：这次为什么改，以及每个被改对象（条目编号、`charter`、`people:<编号>`、`options`）各自的理由。旧修订的文件保留。

```bash
node scripts/plan.mjs diff plan.r1.json plan.r2.json --out 变更对照.md
```

对照把「主动改的」和「脚本重排连带变化的日期」分开列。没写理由的改动、跳号、编号挪作他用都报错。

## 9. 牛马之家适配

```bash
node scripts/plan.mjs export plan.json --out <文件> --run-id <运行编号> \
  [--baseline-state pending-calibration|test-baseline] [--previous <上一修订>]
```

导出 `nmh-handoff/1.0` 的 `project_plan` 对象，给项目推进那一环读。

- 给下游当测试基线用时，`render`、`diff`、`export` 都带 `--baseline-state test-baseline`，人读稿和机读件写同一个状态。
- `status.decision` 固定 `none`。`baselineState` 默认 `pending-calibration`（待校准）；`test-baseline` 只用于测试，且要另有总控出的模拟采纳才算被选中。脚本拒绝导出 `confirmed`：正式基线只在常浩确认后成立。
- 新项目没有工作台编号：`plan.projectId` 写本地临时编号，`projectIdState` 写 `local-temp`。工作台现有的提交工具要已有项目，也不接受智能体新建项目，所以新项目的计划只能离线交付，不能借提交工具建项目。
- 演示数据 `sourceMode: "demo"`，编号以 `DEMO-` 开头。真名、内部价格、原始聊天内容不进计划文件。
- 字段对应：里程碑 → 工作台里程碑（名称、交付要求、验收条件、计划日期）；任务 → 任务（标题、负责人、截止）；说明书 → 项目档案。状态字样用工作台现有取值，计划里不出现「已验收」「已确认交付」。

## 10. 源文件骨架

```json
{
  "planFormat": "bpr-plan/1",
  "plan": { "localId": "TMP-…", "objectId": "…", "projectId": "…", "projectIdState": "local-temp",
            "revision": 1, "asOf": "2026-12-18T17:30:00+08:00", "startOn": "2026-12-21",
            "sourceMode": "demo", "baselineState": "pending-calibration", "ownerDecision": "none",
            "evidenceRefs": [], "gaps": [] },
  "calendar": { "workdays": [1, 2, 3, 4, 5], "holidays": [] },
  "people": [{ "id": "design", "label": "设计", "availableWeekdays": [3] }],
  "charter": { "name": "…", "classification": "new-project", "projectType": "功能型",
               "problem": "…", "baseline": "…", "goal": "…", "deadline": "2026-12-25",
               "owner": "…", "stakeholders": [], "constraints": { "fixed": [], "movable": [] },
               "outOfScope": [], "acceptanceEvidence": ["…"],
               "assumptions": [{ "id": "A1", "text": "…", "affects": ["条目编号"], "ifWrong": "…" }],
               "questions": [{ "ask": "…", "default": "…", "changes": "…" }] },
  "items": [],
  "options": [],
  "changeLog": []
}
```

`asOf` 用带 `+08:00` 的本地时间写；不写 `startOn` 时从 `asOf` 之后第一个工作日开始排。完整例子见 `tests/fixtures/`：`np1.r1.json`（排不进期限的新项目）、`np1.r2.json`（一次变更）、`pm1.replay.json`（功能型）、`pm2.replay.json`（指标型）、`todo.json`（临时待办）、`subtask.json`（子任务）。

## 11. 脚本管不了的

- 工期估得对不对。脚本只保证按这些工期没算错、没撞期。
- 可检验标准写得好不好。脚本只查有没有。
- 别的项目占用了谁多少时间。每人每天的上限按 1 算。
- 半天以内的先后。排期最小单位是天，同一天的先后只能用 `sameDay` 和 `load` 近似。
