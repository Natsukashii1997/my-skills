# {{项目名}} 协作约定（Codex / Claude 必读）

{{一句话说明}}。进入顺序：本文件 → [CURRENT.md](CURRENT.md)（当前状态与唯一下一步）。需求以 [{{需求文件}}]({{需求文件}}) 为准。所有面向用户的文字用简体中文。本文件只放怎么开始和做什么事之前读哪份；操作细节在 [docs/OPERATIONS.md](docs/OPERATIONS.md)，按需读对应一节。

## 做什么事之前读哪份

| 要做的事 | 先读 |
|---|---|
| 改需求、加功能 | [{{需求文件}}]({{需求文件}}) |
| 排障、改脚本、装 launchd 或定时任务 | 先 `grep -n 关键词 docs/LESSONS.md`，再搜全局坑 `/Users/nat/Documents/ChatGPT/个人/work/agent-kit/LESSONS.md` |
| 开需求、拆任务、实现、审查 | 下面「Agent skills」一节 |
| 写交接、验收别人的交接 | [docs/templates/handoff.md](docs/templates/handoff.md) 骨架；[OPERATIONS](docs/OPERATIONS.md)「交接写法」「报告与验收」 |
| 改界面、交互、文案、数据格式，或判断某处算不算已定 | [docs/DECIDED.md](docs/DECIDED.md) 已定内容登记表；网页基线截图对比用 `scripts/ui-baseline.mjs` |

项目长出接口、样式、发布等文档后，在这张表里加一行。

## 分工

- 以用户每轮明确授权的范围为准；授权外的不做。
- 一次只做一件授权的事；范围外发现的问题按全局指令「代码库归你」一节（`~/.claude/CLAUDE.md` 第 3 节）处理：相关的顺手修、交付时分「要求的」「顺手改的」两栏列出；会改变已有行为或碰已定内容的先问；不相关的记进交接。
- 并行的会话各开独立 worktree，不在同一目录改代码；做不到时照全局坑 G-04，只提交自己的改动。

## 运行

```sh
node --test tests/*.test.mjs     # 交接格式
h="${AGENT_KIT_STATE_DIR:-$HOME/Library/Application Support/agent-kit}/runtime/git-hooks"; if test -x "$h/pre-push" && test -x "$h/commit-msg" && test -f "$h/check-rules.mjs"; then node "$h/check-rules.mjs" .; else echo "跳过共用规则检查（未运行，不代表通过）：本机没装 agent-kit 共用钩子"; fi   # 只跑通用规则检查（共用实现在 agent-kit git-hooks/，本仓库设置在 scripts/hooks.json）
h="${AGENT_KIT_STATE_DIR:-$HOME/Library/Application Support/agent-kit}/runtime/git-hooks"; if test -x "$h/pre-push" && test -x "$h/commit-msg" && test -f "$h/check-rules.mjs"; then git config core.hooksPath scripts/hooks; else echo "没设 core.hooksPath：本机没装 agent-kit 共用钩子，设了会拦下所有提交和推送"; fi   # 装提交、推送前的必经检查（每个克隆、每台电脑各一次；不用 --no-verify 绕过）。钩子只转发到 agent-kit 共用实现，所以装好了才设
node scripts/ui-baseline.mjs shoot     # 网页项目：拍基线截图到 docs/design/baseline/
node scripts/ui-baseline.mjs compare   # 网页项目：和基线逐页对比，差异图写到证据目录
```

规则检查和设 `core.hooksPath` 那两条，各自先查本机装没装 agent-kit 共用钩子（运行目录 `h` 里 `pre-push`、`commit-msg` 可执行，`check-rules.mjs` 存在），每条都能单独在新开的 shell 里跑。没装的，装机（agent-kit 主目录 main 上 `node tools/install.mjs --apply`，它还会改全局 Claude、Codex 配置）先问用户。

## 结构

```
AGENTS.md            入口（本文件）
CURRENT.md           当前状态与唯一下一步；每轮交接写在顶部
{{需求文件}}          需求
.github/
  pull_request_template.md  PR 正文模板（交接写在 PR 里）
  workflows/ci.yml   CI：job 名 `check`，合并执行器只合检查全过的版本，main 的分支保护也要求它
docs/
  agents/            Matt Pocock 技能读的约定：issue 看板、分流标签、领域文档
  DECIDED.md         已定内容登记表（用户选定、验收过的界面、交互、文案、数据格式）
  design/            网页项目用到时再建：pages.json 页面清单、baseline/ 基线截图
  LESSONS.md         本项目的坑（排障、改脚本前先搜）
  OPERATIONS.md      操作手册：交接写法、报告与验收
  templates/handoff.md  交接一节的骨架
scripts/
  hooks/             提交、推送前钩子：只转发到 agent-kit 共用实现（git-hooks/）
  hooks.json         本仓库的钩子设置：推送前跑哪些测试、规则检查扫哪些目录、依赖白名单
  ui-baseline.mjs    网页项目的基线截图：拍基线、对比（配 ui-baseline.spec.mjs）
tests/               node:test 测试
```

## Agent skills

开发流程用 Matt Pocock skills（`~/.agents/skills/`）：大活走 `to-spec` → `to-tickets` → `implement` / `tdd` → `code-review` → PR；小改（一张 issue、一天内做完）跳过 `to-spec`。Claude 用 `/技能名`，Codex 用 `$技能名`；这几个技能只在点名时加载，不会自动触发。

### Issue tracker

需求、规格与任务用本仓库 GitHub Issues。见 `docs/agents/issue-tracker.md`。

### Triage labels

五个默认分流标签。见 `docs/agents/triage-labels.md`。

### Domain docs

single-context：根目录 `GLOSSARY.md` 与 `docs/adr/`，用到时再建。见 `docs/agents/domain.md`。

改动怎么走、分支怎么起名、交接写在哪、怎么合并：见 `/Users/nat/Documents/ChatGPT/个人/work/agent-kit/工程流程.md`。

## 规则

- 验证用的备份、日志等证据放 `{{证据目录}}`，不放 `/tmp`（全局坑 G-01）；私人数据与完整日志不进仓库。
- 本机服务只监听 127.0.0.1；新增依赖先改 `scripts/hooks.json` 的 `checkRules.allowedDeps`，并在交接里说明理由（`check-rules` 会查）。
- 页面上的时间经统一的格式化函数按北京时间显示，不直接截取 ISO 字符串（全局坑 G-02，`check-rules` 会查）。
- 产品界面只做电脑版：不新加窄屏断点、`grid-cols-1 md:` 这类先手机后电脑的类、汉堡菜单和底部标签栏（全局规则「产品界面只做电脑版」，`check-rules` 只查 `src`、`server` 里本分支新加的行，源码目录不同的在 `scripts/hooks.json` 的 `checkRules` 里加 `scan`）。常浩点名要手机版的页面，把文件列进 `scripts/hooks.json` 的 `checkRules.mobileOk`（相对仓库根目录，`*` 不跨目录、`**` 跨任意层、`?` 一个字符），并在「说明」里写哪天点的名；项目写明支持手机的，在 `checkRules.off` 里关掉 `desktop`，在「说明」里写依据。

## AI 接入

本应用当前不调用 AI。加第一个 AI 功能时，照 agent-kit `docs/AI接入规范.md` 把这一节写全（执行方、接入方式、功能清单、对外开放、数据对象），和设置页保持一致。不是应用项目（skill 库、规则库、纯脚本）的，删掉这一节。

## 交接格式

每轮完成后，在 CURRENT.md 顶部新增一节（旧节保留在下面，过长时归档到 `docs/history/`），骨架照抄 [docs/templates/handoff.md](docs/templates/handoff.md)；`tests/handoff-format.test.mjs` 会检查顶部一节有没有日期、「时间：开工」「测试：」「验证环境：」「外部前提与实测：」「本轮新坑：」五行，新坑编号在 LESSONS 里要存在。每一行怎么写、报告与验收的防伪造五条见 [OPERATIONS](docs/OPERATIONS.md)「交接写法」「报告与验收」；没做就写「未做」。
