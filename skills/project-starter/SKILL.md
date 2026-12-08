---
name: project-starter
description: 「项目起步」：给新项目、或还没有 AGENTS.md / LESSONS 的项目铺 Claude 与 Codex 接力用的两层骨架：协作规矩（AGENTS 入口与导航表、LESSONS 与三级升级、交接模板与格式测试、防伪造五条、提交和推送前钩子（转发到 agent-kit 共用实现，差异写 scripts/hooks.json）、已定内容登记表、网页基线截图对比、GitHub CI（合并执行器的合并条件））和 Matt Pocock 开发流程（GitHub Issues 看板、分流标签、领域文档约定、AGENTS 里的 Agent skills 一节）。仅在用户要求给项目铺协作骨架、或显式调用 project-starter 时使用；先列计划等确认，不覆盖已有文件。
metadata:
  version: "0.8.0"
  governance:
    network: required
    external-writes: required
    destructive-actions: none
    credentials: required
    dependencies:
      - node
      - git
      - gh
---

# 项目起步

把一套中性的两层骨架铺进一个项目。协作规矩这层（agent-kit 管）：AI 读的入口、坑怎么记怎么升级、每轮怎么交接、交接写得对不对由测试查、能机检的规矩由脚本查（含 LESSONS 每条的「升级」行、大改动的改前改后对照）、用户定过的内容登记在哪、网页界面怎么和基线截图比。开发流程这层（Matt Pocock skills 管）：`docs/agents/` 三份约定和 AGENTS 里的「Agent skills」一节，`to-spec`、`to-tickets`、`implement`、`tdd`、`code-review` 等技能都从这里读 issue 看板和标签。骨架只有一份，就在本 skill 的 `skeleton/`（`/Users/nat/Documents/ChatGPT/个人/work/my-skills/skills/project-starter/skeleton/`）。

## 先判断适不适用

先看项目根目录有没有 `AGENTS.md`。已经有的（只缺开发流程这层），不用本 skill，也不出铺骨架的计划：直接告诉用户改用 `setup-matt-pocock-skills`（在 `~/.agents/skills/`），内容照本 skill 的 `skeleton/docs/agents/` 和骨架 AGENTS 里「Agent skills」一节写。本 skill 不改任何已有文件；`setup-matt-pocock-skills` 要往已有 AGENTS.md 末尾追加「Agent skills」一节的，原文一个字不动，并且要用户单独同意。没有 `AGENTS.md` 的才往下走。

## 先问清（已知的不重复问，一次问完）

1. 项目目录（绝对路径）和项目名。
2. 需求或说明文件是哪份；没有就写「暂无」。
3. 证据目录：验证用的备份、日志放哪（默认 `~/Library/Application Support/<项目英文名>/evidence/`，不放 `/tmp`）。
4. 是不是独立 git 仓库（`git -C <项目> rev-parse --show-toplevel` 是否等于项目目录）；不是的话要不要 `git init`，由用户定。
5. GitHub 仓库：默认 `Natsukashii1997/<项目英文名>`。还没有远端的，问用户要不要建仓库，默认建**公开**仓库（常浩 2026-11-18 定：名下仓库全部公开、新仓库默认公开，省 GitHub Actions 额度）；建仓和推送都是外部写入，用户同意才做；推送前确认没有真密钥、令牌。

## 步骤

1. 记开工：`date '+%F %H:%M'`。
2. 只读预检：`ls -la <项目>`；对 `skeleton/` 里每个文件，看项目里有没有同名文件。已有的一律不覆盖，列为冲突，问用户怎么并。再看本机装没装 agent-kit 共用钩子，三个文件都在才算装好：`h="${AGENT_KIT_STATE_DIR:-$HOME/Library/Application Support/agent-kit}/runtime/git-hooks"; test -x "$h/pre-push" && test -x "$h/commit-msg" && test -f "$h/check-rules.mjs" && echo 已装 || echo 没装`。
3. 给用户看计划：将新建的文件清单、每个占位填什么、冲突怎么处理。本机没装 agent-kit 共用钩子的，把装机单独列一项，写明它会改全局配置（见第 7 步），用户单独同意才装。**等用户确认再写。**
4. 复制：`cp -Rn <本 skill 目录>/skeleton/. <项目>/`（`-n` 不覆盖已有文件）。
5. 填占位，填完 `grep -rn '{{' <本次新建的文件>` 必须为空：
   - `AGENTS.md`：`{{项目名}}`、`{{一句话说明}}`（这是什么、给谁用）、`{{需求文件}}`、`{{证据目录}}`。没有需求文件时，把引用它的那句和那一行改成「暂无需求文件」。
   - `docs/agents/issue-tracker.md`：`{{GitHub仓库}}`。
   - `CURRENT.md`：`{{日期}}`、`{{阶段}}`、`{{下一步}}`、`{{执行方}}`（Claude / Codex）、`{{提交状态}}`、`{{开工时刻}}`、`{{测试结果}}`、`{{检查输出}}`、`{{遗留}}`。
6. 按项目实际改 `AGENTS.md`：「结构」列出项目里已有的目录和文件；「运行」加项目自己的命令；「规则」不适用的条删掉。`scripts/hooks.json` 只写和 agent-kit 默认值不同的地方（写法和默认值见 agent-kit `git-hooks/config.mjs`）：源码目录不是默认的 `src`、`server` 时，在 `checkRules` 里加 `scan` 指向项目源码目录；项目已有依赖要列进 `checkRules.allowedDeps`，并在交接里写明。共用规则检查各条的范围不一样（见 `config.mjs` 开头的写法说明）：常规源码规则扫 `scan` 目录里 `exts` 列的扩展名（默认 JS / TS、Vue、Svelte）；`set -u` 那条扫 `scanSh` 目录里的 `.sh`；「只做电脑版」在 `exts` 之外还扫样式和模板（`.css`、`.scss`、`.less`、`.html` 等）；依赖白名单查 `package.json`。别的技术栈（如 Python）的源码没有对应的检查：不靠改 `scan` 假装能查，在交接里写明，要查的写进项目自己的测试。
   - 网页项目：基线截图要用 `@playwright/test`（已在 `allowedDeps` 里）。装依赖、建 `docs/design/pages.json`（格式见 `scripts/ui-baseline.mjs` 开头）列进第 3 步的计划，用户同意再装；第一次拍基线等用户验收界面的那一轮再拍，并登记进 `docs/DECIDED.md`。
   - 不是网页项目：删掉 `scripts/ui-baseline.mjs`、`scripts/ui-baseline.spec.mjs`、`tests/ui-baseline.test.mjs`，`scripts/hooks.json` 白名单里的 `@playwright/test` 和 AGENTS.md 里提到它们的几处一起删；`docs/DECIDED.md` 照样留着（文案、交互、数据格式也会定）。给用户的计划里要逐项写出这三处：删哪三个文件、从 `scripts/hooks.json` 的 `checkRules.allowedDeps` 删 `@playwright/test`、删 AGENTS.md 里的哪几处引用，不用「相关的地方一并删掉」这类概括代替。
7. 跑 `node --test tests/*.test.mjs` 和共用规则检查（在项目根目录，用 AGENTS「运行」里那条先查装好没有的命令，本机没装时它打印「跳过共用规则检查（未运行，不代表通过）」），把原样结果填进 `CURRENT.md` 顶部那一节，再跑一次测试；规则检查没跑的，`{{检查输出}}` 填「未运行：本机没装 agent-kit 共用钩子（用户没同意装机）」。本机还没装 agent-kit 共用钩子时不自己顺手装：agent-kit 的 `node tools/install.mjs --apply` 除了钩子，还会改 `~/.claude/settings.json`、`~/.codex/hooks.json`、`~/.codex/rules/agent-kit.rules` 这些全局配置。用户在第 3 步单独同意了，才在 agent-kit 主目录 main 上跑；没同意就跳过规则检查和第 7b 步，写进交接。
7b. 装钩子：只在第 2 步查出已装、或用户同意装机并装好之后做，用 AGENTS「运行」里那条先查装好没有再设 `core.hooksPath scripts/hooks` 的命令（本机配置，不进仓库）。钩子只是转发：实现在 agent-kit `git-hooks/`，运行目录里没有就拦下所有提交和推送，所以没装好时不设。全量测试超过 3 分钟的项目，在 `scripts/hooks.json` 里加 `prePushTests`，只跑快的部分，并在 AGENTS「运行」写明全量在哪跑。不在 git 仓库里时跳过，写进交接。
8. 有 GitHub 远端时，把 `docs/agents/triage-labels.md` 里的 5 个标签建上：`gh label create <标签> --description <含义> --force`（外部写入，列进第 3 步的计划，用户确认后再做）。
8b. 有 GitHub 远端时，接上合并执行器（常浩 2026-12-07 定所有项目默认走它，digital-twin#489）。没有 GitHub 远端、用户也不建仓库的，跳过这一步，不列进计划。没有远端、用户在第 5 步同意建仓库的，建好仓库后接着走这一步；同意建仓库不等于同意下面两项，名册登记和分支保护仍要各自经用户同意，计划里写成「建仓库之后才做、到时再确认」。origin 配了 GitHub 地址的，先只读核验仓库在不在（`gh repo view <仓库全名>`）：不存在就问要不要建（外部写入，同第 5 步）；网络、权限、账号认不出时停下说明，不当作不存在；仓库建好、第一次推送、`check` 跑过之后才有下面的分支保护。
   - ① 名册：先在 digital-twin 的 `projects.json` 里按完整仓库名（owner/repo）查这个项目，`projects` 和 `inventory` 两部分都查。inventory 是不参与派单的仓库记录，分类有冻结、待删、退役、沙盒、拆外壳、只登记等；查的时候 `github` 字段和 `path` 里 `github:owner/repo` 写法的都要对。完整仓库名在 inventory 里出现的，不自动登记成活跃项目，报告它原来的分类和说明，交常浩定。已有、唯一一条、是「活跃」且 `path`、`main` 对得上：不用再登记。没有：照已有项目的写法加一条（`category` 写「活跃」，`github` 写仓库全名），走 digital-twin 的 PR；这个 PR 让执行器多覆盖一个项目，执行器不会自己合，要常浩回一次「合并」作准入（digital-twin#490）。已有但冻结、`path`/`main` 对不上、或同一仓库登记了不止一条：不新增，停下说明情况交常浩定（改这些也要他回「合并」）。仓库身份、路径或主分支有冲突时只报告证据、暂停，不推荐改 origin、另建替代仓库或给别的仓库新加名册条目来绕过冲突，怎么处理由常浩定。暂停的是和这个仓库有关的远端操作（推送、标签、名册、分支保护，以及骨架里要填仓库名的地方）；本地文件铺不铺另作一件事问用户，没确认不铺，也不能把「先本地铺」当成仓库身份已经解决。名册 PR 合入后拉齐 digital-twin 主目录，执行器只认和 GitHub 上一致的本机名册，拉齐了准入才算完成。
   - ② 分支保护：第一次推送、`check` 跑过一次后，给 main 开分支保护，要求 `check` 通过：`gh api -X PUT repos/<仓库全名>/branches/main/protection --input -`，内容照 personal-ai-os（`required_status_checks` 为 `{"strict":false,"contexts":["check"]}`，`enforce_admins` false，其余为 null 或 false）。管理员仍能绕过它，它不是执行器之外的独立兜底。
   - ①②都是外部写入，列进第 3 步的计划，用户确认后再做。
   - CI：骨架的 `.github/workflows/ci.yml` 就是执行器要的 CI（job 名 `check`，不加 paths 过滤）。项目不是 Node 的，保留 Node 22、共用规则检查和 `node --test tests/*.test.mjs`（跑骨架自带的交接格式测试），另加一步跑项目自己的测试；job 名保持 `check`。它钉着 agent-kit 的一个提交号：agent-kit 共用检查更新后，要升级的话改这个提交号并看 CI 跑过；已经起步的项目不跟着骨架变，各自改。
9. 用户同意提交时才提交，只提交本次新建的文件。

## 不做

- 已经有 AGENTS.md 的项目只缺开发流程这层时，不用本 skill，改用 `setup-matt-pocock-skills`，内容照 `skeleton/docs/agents/` 和 AGENTS 里那一节写。
- 不复制别的项目的业务规则、视觉规矩、发布脚本、巡检或定时任务；项目长出这些需要时，再在它自己的 AGENTS.md / OPERATIONS.md 里加。
- 不改项目已有文件（含需求文件），除非用户本轮点名。
- 不建 launchd 或定时任务，不 `git init`、不提交，除非用户本轮同意。
- 不往骨架里写任何人的私人信息、账号或凭据。

## 骨架怎么进化

在某个项目里发现骨架（模板、测试）该改的，先出提案、用户批准，再改本 skill 的 `skeleton/`，按本仓库流程走 PR；已经起步的项目不自动同步，需要时按 diff 手工带过去。

钩子（pre-push、commit-msg）和规则检查不在这里改：实现只在 agent-kit `git-hooks/` 留一份，骨架只铺几行转发和 `scripts/hooks.json` 模板（agent-kit#133）。在那边改、装机后，所有转发的项目一起生效，不用手工带。
