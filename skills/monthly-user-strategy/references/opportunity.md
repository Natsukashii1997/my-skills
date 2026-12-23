# 机会清单与离线交接（第 3 轮、第 6 步用）

定案单位是一条机会，不是整份报告。常浩以后在页面上逐条采纳、改后采纳、暂缓或退回；促销和战役只围绕被采纳的条目起草。所以每条机会要做到：**下游不看整份报告，也知道给谁、做什么、不能说什么、什么时候回看。**

本技能只交候选。采纳只在牛马之家页面，机会里不写任何「已采纳」「已选」字样；测试用的模拟采纳由别人另出。工作台现在还收不了机会（服务端只接受空数组），所以只生成离线文件，不提交。

## 1. 写哪些机会

- 第四章 4.2 的每个机会主题对应一条 `candidate`（候选）。
- **至少一条 `dropped`（主动放弃）**：一个看上去合理、认真看过之后决定不做的方向。写清它为什么会被提出来、为什么放弃、放弃它损失什么、什么情况下重开。「没什么可放弃的」不成立：资源有限，选了就有没选的。
- 证据只够「先查原因」的，也可以是候选，把动作写成查证，不写成投放。

## 2. opportunities.json

```json
{
  "runId": "<本次运行编号>",
  "asOf": "<本稿截至时间，带时区>",
  "report": {
    "objectId": "RPT-2026-12", "revision": 1, "reportLevel": "条件性策略版",
    "chapterOne": { "target": "本期争取谁", "keyChange": "最重要的变化", "why": "为什么", "giveUp": "主动放弃什么", "resources": "需要调哪些资源", "falsifiers": ["什么事实会改变判断"] },
    "review": { "machineCheck": "passed / failed / not-run", "contentReview": "独立审核 26/30 通过 / 自评 / not-run" }
  },
  "opportunities": [ { "...": "见下表" } ]
}
```

| 字段 | 必填 | 写什么 |
|---|---|---|
| `opportunityId` | 是 | `OPP-<月份>-<两位序号>`，月份就是本期；输入里有演示数据时前面加 `DEMO-` |
| `name` | 是 | 不超过 20 字 |
| `disposition` | 是 | `candidate` 或 `dropped` |
| `audience` | 是 | 目标用户：哪类人、新签还是续费、处在什么状态 |
| `node`、`window` | 是 | 学业节点；窗口 `{ from, to }`（可以是「考前 20 天」这类相对时间，知道日历日期再加 `calendarFrom`、`calendarTo`）|
| `observedChange` | 是 | 可观察到的变化，带数字和口径，数字取自 `snapshot.md` |
| `keyNeed`、`barrier` | 是 | 关键需求；决策障碍 |
| `supportEvidence` | 是，至少 1 | 每项 `{ ref, note }`，`ref` 指向输入对象或证据位置 |
| `counterEvidence` | 是，至少 1 | 反例和不利证据。找过没找到，写找过哪里 |
| `alternativeExplanations` | 是，至少 2 | 每项 `{ explanation, wouldSee, status }` |
| `pushSku` | 是 | 主推。必须是已核对的产品卡；没核对的要么不写，要么标 `skuState: "needs-card-verification"`。放弃项给空数组 |
| `notPushSku` | 是 | 每项 `{ sku, reason }` |
| `priorityReason`、`tradeoff` | 是 | 为什么排这个位置；做它挤掉什么、不做损失什么 |
| `constraints` | 候选必填 | 不许承诺什么、供给限制、价格状态 |
| `ownerRole` | 是 | 牵头部门。**不编人名**，写「负责人待指定」|
| `metric`、`metricDetail` | 候选必填；放弃项不用写，脚本补「不设：本期主动放弃」| `metricDetail`：`indicators`（看什么）、`comparison`（对照谁、基线多少）、`readAt`（读数日，不早于最后一批人的成熟日；成熟天数不知道就写「查清成熟天数后定」）。试做按 `design.md` 第 5 节六件事写 |
| `reviewAt` | 是 | 复查日 `YYYY-MM-DD`，晚于本稿截至日。成熟天数还没查清时，填「查清成熟天数」那一项的截止日，到那天再定读数日 |
| `falsifiers` | 候选必填 | 什么结果会推翻这条机会，以及推翻后下一步 |
| `confidence` | 是 | 〔已验证〕〔有依据的判断〕〔待验证假设〕 |
| `forPromotion` | 候选必填 | 给价格试算的方向：该不该动价、候选机制的方向、要它回答的问题、禁区（`doNot`）。**不写金额、折扣、赠课数量** |
| `forCampaign` | 候选必填 | 给战役的方向：要改变的行为、唯一动作、不许出现的说法（`doNot`）|
| `dropReason` | 放弃项必填 | 放弃的原因 |
| `evidenceRefs`、`gaps` | 至少有一样 | 证据指针 `{ ref, locator, at }`；缺口 `{ what, affects, canProceed, minimalFix }` |

报告第四章 4.2 和机会清单用**同一个编号**；机会的主推要和第五章角色表里的「主推」一致。

## 3. 生成交接文件

```sh
node scripts/handoff.mjs <工作目录>/opportunities.json --inputs <工作目录>/inputs.json --report <工作目录>/report.md --out <工作目录>/handoff.json
```

`report.objectId` 只用字母、数字和 `. _ : -`（如 `RPT-2026-12`，演示数据前加 `DEMO-`），不用标题。

机制和现象的名字哪里都可以写（「候选机制：赠课类」「不做立减」「对到手价敏感」），**带数字的价格、折扣、赠送量哪里都不写**，证据备注和 `report.chapterOne` 也一样：客户报了预算，写「总价超预算」，不写数。只有 `constraints`、`doNot`、不推理由、替代解释和缺口不扫。检查按关键词，会漏，写的人自己先守住。

脚本逐条查上表，查到金额或具体优惠、自己写的采纳、主推没核对、没有放弃项、等级越级（带着候选的主推再判一次）就拦（退出码 2，不写文件）。通过后产出一个 `strategy_report` 加若干 `strategy_opportunity`，格式是牛马之家 Skill 并行开发批次的 `nmh-handoff/1.0`：演示还是真实、可见范围、依赖哪些上游对象，都从 `inputs.json` 继承；「本人决定」一律 `none`。

有批次校验脚本时再跑一遍它（位置由总控给），把命令和原样输出写进交付答复。

## 4. 和下游怎么分

| 谁 | 拿什么 | 本技能不替它做 |
|---|---|---|
| 价格试算（月度促销）| 被采纳机会的 `forPromotion`、`pushSku`、`constraints` | 金额、折扣、到手价、贡献试算 |
| 营销战役与物料 | 被采纳机会的 `forCampaign`、`audience`、`window`、`constraints` | 战役主题、渠道节奏、物料清单 |
| 经营复盘 | `metricDetail`、`falsifiers`、`reviewAt` | 判断执行了没有、有没有效 |
