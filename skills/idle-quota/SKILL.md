---
name: idle-quota
description: 「闲置额度」：Codex 或 Antigravity（Gemini）的额度快到重置还没用完时，由 Claude 读额度、从各项目里找出现成的活、按固定菜单派给它们做，交回后逐单核实，最后汇成一张清单；只做到报告和 PR。用户说「Codex 额度没用完」「Antigravity 额度还剩很多」「把剩的额度花掉」「额度别浪费，找点事给它做」「闲置额度」时使用。不适用：点名让 Codex 做某一件具体的事（直接照 agent-kit 派 Codex）；要独立质疑一个方案（thinking-review）；PR 的工程审查；Claude 自己的额度；只问额度还剩多少（跑 agent-kit 的 probe-agents）。
metadata:
  version: "1.0.0"
  governance:
    network: optional
    external-writes: optional
    destructive-actions: none
    credentials: none
    dependencies:
      - node
      - git
      - gh
---

# 闲置额度

Codex 和 Antigravity 的额度按周重置，没用完就作废。目标不是把数字花光，是把快作废的额度换成**对项目有用、又不占常浩精力**的东西。换不成有用的东西，宁可让它作废。

分工：脚本只读额度；你（Claude）找活、写简报、派单、核实、汇报；Codex 和 Gemini 只干活，它们交回的东西在你核实之前都只算草稿。

```bash
S=~/.claude/skills/idle-quota/scripts/quota.mjs
K=~/Documents/ChatGPT/个人/work/agent-kit
node $S            # 额度读数和能不能派
node $S --json
```

## 1. 先读额度，定这一轮派给谁

跑 `node $S`，每家一个结论：

| 结论 | 怎么办 |
|---|---|
| 可以派 | 照下面做 |
| 不闲 | 照现在的速度它自己用得完。常浩点名说「花掉」才派，并把这句读数原样告诉他 |
| 等重置 | 5 小时窗口快满。写明几点重置，这一家这一轮不派，不为它等 |
| 不派 | 到保留线了，不派，常浩点名也先告诉他读数、等他再说 |
| 未核实 | 不派。读数拿不到不当成有额度 |

保留线：Codex 周额度用到 80%、Antigravity 用到 90% 就停（Codex 和 Hermes 共用一个账号，所以多留）。**每交回一单重跑一次 `node $S`**，结论不再是「可以派」就停（常浩点名时的「不闲」照旧可派）。

再跑 `node $K/tools/probe-agents.mjs`：Codex 没登录、Antigravity 桌面版没开的，这一轮不派那一家，在汇报里说一句要他做什么才能用上。

## 2. 找活

读 [references/menu.md](references/menu.md)，按菜单从上往下，在名册（`~/Documents/ChatGPT/个人/work/digital-twin/projects.json`）的活跃项目里扫**真实存在**的候选。菜单每一项都写了去哪找、什么样的算合格。

一件事要同时满足这五条才派，缺一条就跳过：

1. 一段简报说得清，不靠这个会话的上下文。
2. 做完能核实：有测试能跑、有 diff 能读，或每条结论带出处。
3. 只做到报告或 PR。不碰全局规则的「先问清单」，不改 `docs/DECIDED.md` 登记过的东西，不改已有功能的行为。
4. 没有别的会话或开着的 PR 正在做同一件事（查 `gh pr list`、issue 上的认领留言）。
5. 做坏了丢掉就行，不会留下要人收拾的东西。

找不到合格的活就不派，照实说「这一轮没有值得派的」。不为了花额度编任务。

## 3. 定单

不把候选列给常浩挑，自己定，定完直接派：

- 一轮最多 Codex 3 单、Antigravity 3 单。Codex 一单一单串着派；Antigravity 可以同时发。
- 优先级就是菜单顺序；同一级里先挑离常浩当前主线近的项目。
- 同一个项目同一轮只派一单会改文件的活。
- 常浩说了范围（「只给驿窗找活」「只要调研」）就照他说的。

## 4. 派单

**Codex**（能读代码、能跑测试、断网、不能提交）：

```bash
git -C <项目主目录> fetch -q origin
git -C <项目主目录> worktree add <项目>/.claude/worktrees/idle-<短名> -b claude/idle-<短名> origin/main
node $K/tools/codex-worker.mjs <工作树> "<简报>" --timeout 45
```

只用 `codex-worker.mjs`，不直接调 `codex exec`（本机 Codex 默认配置是完全访问）。脚本拒绝派活时照它的提示处理，不绕过。只读类任务也开工作树，简报里写明「不改任何已有文件，结果写到工作树根目录的 `IDLE-REPORT.md`」。

**Antigravity**（只读顾问，碰不到仓库，容易说错）：用驿窗 `start_session`（client `antigravity`，folder 留空），取回复用 `get_message`；取不到时的四种情况照 `$K/协同/agent-profile.md` 第 2 节。驿窗用不了时才用 `agy -p "<简报>" --mode plan --sandbox`。

发给 Antigravity 的材料只能是公开仓库里的内容和网上公开的东西。Vault 笔记、飞书消息、同事和客户的信息、任何受限内容一律不发。

简报照 [references/briefs.md](references/briefs.md) 的模板写，五样都要有：背景、要做什么、不许做什么、怎样算做完、交回什么格式。

## 5. 收货，逐单核实

交回的东西先过你这一关，过了才算数：

- **改了文件的**：读完整 diff；跑项目全量测试；新加的测试要故意改坏一处看它会不会红；改动超出简报范围的整单退回或丢弃。过了由你提交、推分支、开 PR，正文写明「Codex 做，Claude 核实」和核实做了什么，之后照 agent-kit《工程流程》走。
- **只读报告**：每条发现去代码里对一遍。对得上的留下，对不上的删掉，不原样转给常浩。
- **Gemini 的回复**：带链接的每条至少点开核实出处是否真有这句话；标了【推测】的不当事实；它对代码、对现状的任何判断都要你自己查过才采纳。

连续两单核实不过就停掉这一家，这一轮不再派它。丢弃的单把工作树和分支删掉。

## 6. 汇报

一张清单，三段，每条一两句人话，不贴 diff 和日志：

- **能直接用的**：做成了什么、在哪（PR 或文件链接）。
- **要你看一眼的**：要他定什么、你的推荐。发现了问题但修它要动先问清单或已定内容的，放这里。
- **丢掉的**：哪单、为什么。

开头一行写额度：每家派之前和派之后各用了多少、几点重置。

## 7. 记一笔

每轮往 `~/Library/Application Support/agent-kit/idle-quota/runs.jsonl` 追加一行（目录没有就建）：日期、每家额度前后、每单的菜单编号、项目、结果（采用 / 部分采用 / 丢弃）和一句原因。下一轮找活前先读最近 10 行：同一菜单项连着两次被丢弃的，这一轮跳过它，并在汇报里提一句。

## 不许

- 为了花额度派不合格的活，或把一件事拆成几单凑数。
- 让 Codex、Gemini 的产出不经核实进 PR 或进汇报。
- 让它们合并、推送、发消息、改设置、装东西。
- 把受限内容发给 Antigravity。
- 额度到了保留线还接着派。
- 建定时任务自动跑这个 skill（要自动化先问常浩）。
