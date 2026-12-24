# project-starter 修订记录

版本号写在 SKILL.md frontmatter 的 `metadata.version`，和这里最上面一条一致。升版本的规则见仓库 `templates/CHANGELOG.md`：改措辞升修订号，骨架加文件、加检查或步骤升次版本，改骨架文件格式（让已经起步的项目对不上）升主版本。改了 `skeleton/` 的脚本或测试，要把骨架复制到一个空目录、填好占位后跑 `node --test tests/*.test.mjs`（骨架原样跑时 CURRENT.md 还是占位，交接格式那条必然不过）。改完重跑 [evals.md](evals.md)。

还没过闸 2（没做 `skill-governance-audit` 审计，也没经常浩在 PR 上按准入批准），所以停在 0.x。

## 0.9.1 - 2026-12-24

- 骨架 `AGENTS.md`「Agent skills」一节去掉旧路线和「只在点名时加载」，走哪几站、怎么调用改为以 `matt-flow` 为准（#262）。看板、标签、领域文档的写法不变。
- 骨架 `CURRENT.md`、`docs/OPERATIONS.md` 去掉全局规则旧节号。已起步的项目不受影响。
- 只改铺出去的说明文字，不加文件、检查和步骤，所以升修订号。E1–E5 判的是铺骨架前的计划，不涉及这几句，没有重跑盲测。

## 0.9.0 - 2026-12-22

常浩 2026-12-12 批准（agent-kit#272 全局规则消融后续，my-skills#209）。

- 删除：骨架 `AGENTS.md` 的「结构」目录树和第 6 步「「结构」列出项目里已有的目录和文件」。目录树只是复述仓库内容，会过期；各项目 AGENTS 的同一节 12-12 已删。
- 改：骨架「分工」不再指向已删的全局指令「代码库归你」（原 `~/.claude/CLAUDE.md` 第 3 节），只留「碰到已定内容先问、范围外不相关的记进交接」。

## 0.8.0 - 2026-12-07

常浩 2026-12-07 定所有项目默认走合并执行器（digital-twin#489，my-skills#194）。

- 新增：骨架 `.github/workflows/ci.yml`，跑共用规则检查和 `node --test tests/*.test.mjs`，job 名 `check`。合并执行器只合检查非空且全部通过的版本，没有 CI 的新项目走不了执行器。
- 新增：「先判断适不适用」一节放在最前面：已有 AGENTS.md 的直接指向 `setup-matt-pocock-skills`，不出铺骨架计划（第一轮盲测 E3 照常铺骨架，这条原来只写在「不做」里）。
- 第 8b 步补全（#195 审查返修）：没有远端跳过；登记前按完整仓库名查名册，已有就不再登记，冻结、对不上、重复登记的停下交常浩；名册 PR 合入后拉齐 digital-twin 主目录才算准入完成；分支保护不是独立兜底；非 Node 项目保留骨架测试另加自己的测试；钉的 agent-kit 提交号怎么升级。骨架 CI 加 `permissions: contents: read`，第一个 checkout 不留凭据。
- #195 第 2 轮审查返修：第 6 步非网页项目的计划要逐项写出删哪三个文件、从 `checkRules.allowedDeps` 删 `@playwright/test`、删 AGENTS.md 哪几处，不用概括；8b 查名册时 `projects` 和 `inventory` 都查，inventory 里的不自动加回；仓库身份、路径、主分支冲突时只报告、暂停，不推荐改 origin、另建替代仓库或给别的仓库加名册条目；origin 配了 GitHub 地址的先只读核验仓库在不在，不存在问要不要建，网络或权限问题停下不当作不存在。
- #195 第 3 轮审查（通过）的非阻断意见：inventory 的分类写全（冻结、待删、退役、沙盒、拆外壳、只登记），`github` 字段和 `path` 里 `github:owner/repo` 写法都要查；没有远端、用户同意建仓库的，建好后接着走 8b，名册和分支保护仍各自要同意；冲突时只暂停和该仓库有关的远端操作，本地铺不铺另问；frontmatter 的 `network`、`credentials` 改为 required，依赖加 git、gh（实际用 `gh repo view`、`gh label create`、`gh api`、`git push`）。
- evals 新增 E4（有远端的新项目）、E5（已在名册里的项目），E2/E4/E5 判定收紧；三轮盲测（严读 2/5 → 3/5 → 5/5）结果见 evals.md。
- 新增：第 8b 步，有 GitHub 远端时登记进 digital-twin 名册（进名册就在执行器覆盖范围里），并给 main 开分支保护、要求 `check`。两项都是外部写入，列进第 3 步计划。登记名册的 PR 要常浩回一次「合并」作准入（执行器不自己合扩大覆盖的名册改动）。

## 0.7.0 - 2026-11-30

agent-kit 深度梳理批阅单第 8 项（常浩 2026-11-27「1～11 都按推荐」，Natsukashii1997/agent-kit#133）。

- 改动（结构）：钩子（pre-push、commit-msg）和通用规则检查的实现搬到 agent-kit `git-hooks/`，只留那一份，由 agent-kit `node tools/install.mjs --apply` 装进本机运行目录。骨架的 `scripts/hooks/pre-push`、`commit-msg` 换成几行转发：找到运行目录里的实现就 exec，找不到就拦下推送和提交并提示装法。改钩子去 agent-kit 改，装机后所有转发的项目一起生效，不用再按 diff 手工带。
- 新增：`scripts/hooks.json` 模板。各项目的差异（推送前跑的测试 `prePushTests`、规则检查扫的目录 `checkRules.scan`、依赖白名单 `checkRules.allowedDeps`、关掉的规则 `checkRules.off`）只写在这里，写法见 agent-kit `git-hooks/config.mjs`；拼错的键直接报错。
- 删除：`scripts/check-rules.mjs`（含 0.6.0 加的 `desktop`、`nobase` 两条，搬到 agent-kit 共用那份，源码目录改读 `scripts/hooks.json` 的 `checkRules.scan`）、`scripts/hooks/commit-msg.mjs`、`tests/check-rules.test.mjs`、`tests/hooks.test.mjs`（实现和测试都在 agent-kit）。agent-autoloop 对 G-08 的改进（同文件赋过值的变量不报）已回流到 agent-kit 那一份。
- 跟着改：`SKILL.md` 第 6、7、7b 步和「骨架怎么进化」；`AGENTS.md`「运行」「结构」「规则」；`CURRENT.md`、`docs/LESSONS.md`、`docs/templates/handoff.md`、`scripts/ui-baseline.mjs` 里指向 `check-rules.mjs` 的地方；`evals.md` 判定标准里的 `ALLOWED_DEPS`、`SCAN`；`AGENTS.md`「规则」里只做电脑版一条的「目录按项目改 `SCAN`」改成改 `scripts/hooks.json` 的 `checkRules.scan`。
- 装机要单独同意：本机没装 agent-kit 共用钩子时，第 2 步预检查出来、第 3 步计划里单独列一项；`node tools/install.mjs --apply` 还会改 `~/.claude/settings.json`、`~/.codex/hooks.json`、`~/.codex/rules/agent-kit.rules`，用户单独同意才跑，不同意就跳过规则检查和装钩子，写进交接（#142 审查 P1-01）。
- `scripts/hooks.json` 模板只写和默认值不同的 `checkRules.allowedDeps`，不再重复写 `prePushTests`、`checkRules.scan` 的默认值，agent-kit 改默认值时新项目跟着变（#142 审查 P3-01）。手跑规则检查的命令（SKILL 第 7 步、AGENTS「运行」、CURRENT 模板）和转发脚本一样认 `AGENT_KIT_STATE_DIR`（#142 审查 P2-02）。
- 钩子激活和装机绑定：第 2 步预检、第 7b 步和 AGENTS「运行」都按运行目录里 `pre-push`、`commit-msg` 可执行、`check-rules.mjs` 存在来判断装好没有，装好才设 `core.hooksPath`；没装就不设，免得之后所有提交和推送都被转发脚本拦下（#142 审查 P2-05）。
- 手跑规则检查也先查装好没有：AGENTS「运行」里规则检查和设 `core.hooksPath` 两条都写成 `h=…; if 装好; then …; else echo 跳过原因; fi`，每条自带运行目录，能单独在新 shell 里跑（#142 审查 P2-07）；SKILL 第 7、7b 步指向这两条；没跑的检查在 CURRENT 里填「未运行：…」（#142 审查 P2-06）。
- 共用规则检查只认 JS / TS：SKILL 第 6 步写明别的技术栈不靠改 `scan` 假装能查；evals E1 第 4 项改成扫描范围用默认值、不另写 `scan`，E2 第 4 项改成说明查不了 Python 源码（#142 审查 P2-04）。
- 手机版放行改成配置名单：agent-kit#187（常浩 2026-12-02 定）不再认行内「手机版已点名」注释，改成在 `scripts/hooks.json` 的 `checkRules.mobileOk` 里列文件（`*`、`**`、`?` 通配）。`AGENTS.md`「规则」只做电脑版一条、`scripts/hooks.json` 的「说明」跟着改；0.6.0 那条里的注释写法从本版起作废。共用规则检查的默认扩展名加了 `.vue`、`.svelte`；SKILL 第 6 步改成按规则分别写扫描范围（常规源码规则看 `exts`，`set -u` 那条看 `scanSh` 里的 `.sh`，「只做电脑版」另扫样式和模板，依赖白名单看 `package.json`），evals E2 第 4 项改成「没有查 Python 源码的规则」（#142 审查 P2-08）。
- 版本：骨架文件格式变了（已经起步的项目对不上），按规则该升主版本；还没过闸 2，停在 0.x，升次版本。
- 已起步的项目怎么换：各项目单独 PR（agent-autoloop、digiworld、niuma-home、ui-system、postpane、digital-twin；冻结项目不换）。

## 0.6.0 - 2026-11-29

agent-kit 全局指令瘦身 D、E、F 节（常浩 2026-11-29 在问答框逐节选「改」）。

- 新增检查：`scripts/check-rules.mjs` 的 `desktop` 规则，只查 `SCAN` 源码目录（默认 `src`、`server`）里本分支相对 origin/main 新加的行，中文和带空格的文件名也查：`@media (max-width…)`、`grid-cols-1 sm:/md:/lg:`、汉堡菜单和底部标签栏组件名（Hamburger*、BottomTab*、BottomNav*）。已有的响应式代码不报；点名要手机版的行注释写「手机版已点名」。全局规则第 10 节的写法示例和交付前自查交给这条检查，正文随后缩短。
- 放行标记「手机版已点名」要写在这一行的注释里（`//`、`/* */`、`{/* */}`、`<!-- -->`），写在字符串、变量里不算。
- `checkRules(root, { scan })` 可以传自己的源码目录，`SCAN` 支持 `apps/web/src` 这种多层路径（按路径前缀匹配）。
- 新增 `nobase` 规则：有 origin/main 却找不到和 HEAD 的共同提交（浅克隆、历史不相连）时报出来，不再静默当成通过；「改前改后对照」检查同样受益。没有 origin/main 的新项目照旧跳过。
- 新增测试：`tests/check-rules.test.mjs`「只做电脑版」两条（含新加源码以「++ 」开头、多层目录、找不到起点）。
- `AGENTS.md` 模板：「规则」加只做电脑版一条；新增「AI 接入」一节，默认写「本应用当前不调用 AI」，指向 agent-kit `docs/AI接入规范.md`（全局第 14 节搬到那里）。
- `CURRENT.md` 模板：末尾新增「主线」一节和七个状态标记（全局第 12 节主线清单细则搬到 agent-kit `docs/主线清单.md`）。

## 0.5.2 - 2026-11-20

agent-autoloop L-07（常浩 11-20「L-07 同步到骨架和 8 个仓库」）。

- 修复：`scripts/hooks/pre-push` 在跑检查前，把 git 放进 PATH 开头的 `$(git --exec-path)` 去掉，并 `unset GIT_EXEC_PATH`。git 运行钩子时会这样改环境，测试里 `command -v git` 找到的就成了 libexec 里的 git；测试换了 PATH 再跑它，它找不到 `git-upload-pack` 等子命令。agent-autoloop 第一次带钩子推送时，3 条安装测试只在钩子里失败，终端里全过。和 0.4.1 的 `GIT_DIR` 属同一类：钩子里的环境和终端不一样。
- 新增测试：`tests/hooks.test.mjs`「测试命令找到的 git 和终端里一样」，旧钩子下这条失败。
- 验证：骨架复制到空目录、填占位、`git init`，借 niuma-home 的 node_modules，`node --test tests/*.test.mjs` 原样 `ℹ tests 14` / `ℹ pass 14` / `ℹ fail 0`，`check-rules` 通过；换回 0.5.1 的 `pre-push` 后 `tests/hooks.test.mjs` 为 `ℹ pass 5` / `ℹ fail 1`。验证环境：替身（临时仓库）。
- 已经装过骨架钩子的项目要各自补这一处（本次同步到装了骨架钩子的 11 个仓库，各自 PR）。

## 0.5.1 - 2026-11-20

跨项目复盘补充报告新提案 N4（常浩 11-20「全部批」，改法选推荐：只扩写 G-39、加 PR 模板一栏，不往全局第 11 节加字）。

- 改动（措辞）：`.github/pull_request_template.md`「验证」下加「失败路径」一栏；`docs/OPERATIONS.md`「交接写法」加一行说明怎么写。没加检查，交接格式测试不查这一栏，已起步的项目不受影响。来由：11-12、11-18 两轮安全审计在 8 个仓库查出「读不到、超限、并发、异常被当成空或成功」的高危，对应全局坑 G-39 扩写。

## 0.5.0 - 2026-11-20

Fable 5.2 独立评估挂起 5、挂起 10（常浩 11-20「剩下10项直接开始做」；挂起 5 的规则 11-20 选甲）。

- 改动（行为）：`scripts/hooks/commit-msg.mjs` 认修复类提交的范围变宽。原来只认标题以 fix 或「修」开头；现在标题任意位置有返修、返工、回滚、热修、修复、修正、hotfix、bugfix 也算。不查的：写明别的类型的（`feat:`、`docs:` 等，带 scope 也算）、以 CURRENT / 交接 / 记录 / 文档 开头的，「回退」不算。报错加一句「确实不是修复，写『同类：不适用，<原因>』」。拿 2026-09 以来各仓库 2796 条不重复的真实标题试跑：原来拦 223 条，现在拦 336 条，多拦的里约 10 条是提到返修字样的非修复提交，补一行就过。
- 修复：commit-msg 把 `#` 开头的行一律当注释，「#172 返修：…」这种以编号开头的标题整个被跳过（用 `-m` 提交时 git 不删 `#` 行）。改为只认 git 模板的「# 」和单独的「#」。
- 新增（骨架带回）：`scripts/ui-baseline.mjs` 按 niuma-home main（c8452f2，carvomoto 版是它的子集）接入时的修正带回：`pages.json` 可选项 setup、style、clock、ready、baseline；单像素阈值 0.02（默认 0.2 时米色底、主色调亮一档都比不出来）；workers 1、reducedMotion、关 LCD 子像素文字；截图前逐个加载字体；登录状态放临时目录、跑完删。测试补可选项和固定时间的样本。不带：niuma-home 专用的隔离服务脚本 `ui-baseline-setup.mjs` / `preload`，注释里指过去当写法参照。
- 测试：`tests/hooks.test.mjs` 加一条，样本是 digital-twin、postpane、chatgpt-clipper 等的真实标题（漏拦的 10 条、不该拦的 11 条）；旧钩子跑这条失败。原用例里的非修复样本「prefix: 不是修复」本身含「修复」，换成「prefix: 加导出按钮」。
- 验证：骨架复制到空目录、填占位、`git init`，借 niuma-home 的 node_modules（真 Playwright + Chromium）跑 `node --test tests/*.test.mjs` 原样 `ℹ tests 13` / `ℹ pass 13` / `ℹ fail 0` / `ℹ skipped 0`，`check-rules` 通过；装上钩子后从 worktree 提交、推送实测，主仓库没被改动。验证环境：替身（临时仓库、文件页面）。evals 没重跑（判定标准不涉及钩子和基线工具的选项）。
- 已经装过 0.4.x 钩子的项目要各自换 `scripts/hooks/commit-msg.mjs`；之前它们照旧按开头认。

## 0.4.1 - 2026-11-20

- 修复：`scripts/hooks/pre-push` 从 worktree 推送时会把测试里的 git 操作落到真实仓库上。git 在 worktree 里跑钩子时会带上仓库位置（`GIT_DIR`），测试在临时目录建仓库、提交、推送都继承了它：推送的分支多出测试的提交，主目录被改成裸仓库、不能用，而测试照样全过。钩子现在在跑检查前清掉这些变量（`unset $(git rev-parse --local-env-vars)`）；`tests/hooks.test.mjs` 自己的 git 调用也不再继承。
- 新增测试：从 worktree 真推一次，测试命令里建仓库、提交，核对推送的分支和主目录没被动。旧钩子下这条失败。
- 验证：骨架复制到空目录、`git init` 后 `node --test tests/hooks.test.mjs` 原样 `ℹ pass 4` / `ℹ fail 0`；换回 0.4.0 的 `pre-push` 后 `ℹ pass 3` / `ℹ fail 1`，失败在「测试命令的提交落到了推送的分支上」。
- 已经用 0.4.0 装过钩子的项目要各自补这一处；补之前不要从 worktree 推送，或先 `git config --unset core.hooksPath`。

## 0.4.0 - 2026-11-20

复盘 P4、P5、P6 落到骨架（常浩 11-20 批：P4、P5「批」，P6「批（按改过的）」）。

- 新增：`scripts/hooks/pre-push`（推送前跑 `check-rules.mjs` 和测试，不过就不推；慢项目把 `TESTS` 改成只跑快的部分）、`scripts/hooks/commit-msg` + `commit-msg.mjs`（标题以 fix 或「修」开头的提交，正文没有「同类：」一行就拒绝；「修改」「修订」和 Merge、Revert、fixup!、squash! 不查）；`tests/hooks.test.mjs` 单测加临时仓库真跑，样本含 agent-autoloop #280 的真实提交说明。SKILL.md 加第 7b 步装钩子，骨架 AGENTS「运行」加安装命令。`--no-verify` 由 agent-kit guard-git 拦（agent-kit#97）。
- 改动（格式）：交接模板、PR 模板、OPERATIONS 的「验证」一行拆成「验证环境：真实 / 替身 / 无需」和「外部前提与实测」两行；`tests/handoff-format.test.mjs` 查这两行，验证环境须以真实、替身、无需或「未在真实环境验证」开头（全局第 11 节「替身上通过不算验收」）。已起步的项目手里是旧版测试，不受影响；要跟上就复制新版测试和模板。
- 验证：骨架复制到空目录、填占位、`git init` 后 `node --test tests/*.test.mjs` 原样 `ℹ tests 11` / `ℹ pass 10` / `ℹ fail 0`（ui-baseline 没装 Playwright 跳过 1 条），`check-rules` 通过。验证环境：替身（临时仓库）；evals 没重跑（判定标准不涉及钩子，E1、E2 的计划清单会多出 `scripts/hooks/`，下次重跑时补进期望）。

## 0.3.2 - 2026-11-19

- 改动：骨架 LESSONS「怎么升级」的状态词加「关闭」（坑本身已被代码消除，不再需要升级），写法「〔层级〕关闭（日期，依据）：证据」，同 agent-kit 全局 LESSONS（agent-kit#84，常浩 11-19 批）。只改措辞，`check-rules.mjs` 只查层级词开头，不用改；evals 判定标准不涉及这一句，没重跑。

## 0.3.1 - 2026-11-19

- 改动：骨架 AGENTS「分工」原写「范围外的问题记进交接，不顺手修」，与全局指令「代码库归你」一节（11-10 取消「范围外不顺手修」）相反，0.3.0 两个盲测执行者都报了这处冲突。改为指向全局第 3 节：相关的顺手修并分栏列出，改变已有行为或碰已定内容的先问，不相关的记进交接（常浩 11-19 定）。只改措辞，evals 判定标准不涉及这一句，没重跑。
- 修复：`check-rules.mjs` 的 lessons 规则把标题反引号里的 `<…>`（如剪藏插件 L-02 的 `` `<all_urls>` ``）当成占位，整条不查，漏报。改为先去掉反引号里的内容再判断是不是占位标题；测试加这条真实标题做样本。剪藏插件 chatgpt-clipper#10 补齐升级行时发现。

## 0.3.0 - 2026-11-18（#104）

月度复盘的两条结论落到骨架：教训停在文字层（LESSONS 条目缺「升级」行、升级积压没人发现），已定内容没有基准（认可过的界面被后续提交逐步改偏、大改动丢功能几天后才发现）。

- 新增：`check-rules.mjs` 的 lessons 规则：`docs/LESSONS.md` 每条 L-xx 必须有「- 升级：」一行，开头是〔结构〕〔机检〕〔体检〕〔文字〕〔提醒〕之一（口径同 agent-kit 全局 LESSONS）；代码块里的格式样例不算。测试样本摘自 postpane 的 3 条真实条目。
- 新增：`check-rules.mjs` 的 bigchange 规则：当前分支相对 `origin/main` 改了 100 个文件及以上（含未提交、未跟踪的），CURRENT.md 必须比 `origin/main` 上多一节「改前改后功能对照」；不在 git 仓库、没有 `origin/main` 时跳过。测试按 digiworld 提交 `0f03467` 的规模（760 个文件）造样本。交接模板和 OPERATIONS「交接写法」补上这一节的写法。
- 新增：`docs/DECIDED.md` 已定内容登记表；AGENTS 导航表、结构加指针。
- 新增：`scripts/ui-baseline.mjs`（兼 Playwright 配置）与 `scripts/ui-baseline.spec.mjs`：网页项目拍基线、和基线对比，用 Playwright 自带的 `toHaveScreenshot`，差异图写到证据目录；`tests/ui-baseline.test.mjs` 自测，没装 Playwright 时跳过。`ALLOWED_DEPS` 加 `@playwright/test`。
- 改动：骨架 LESSONS 的格式样例「- 升级：未升级。」改为「- 升级：〔提醒〕未升级。」，「怎么升级」加一条层级词说明；SKILL.md 第 6 步写明网页项目和非网页项目各怎么处理新文件。
- 新增：本文件、evals.md、`metadata.version`（存量 skill 补齐）。
- 修复：过期说法改为指向本 skill 的 `skeleton/`：SKILL.md 开头「源仓库是 agent-kit」、「骨架怎么进化」里的「改 agent-kit 里的 `skeleton/`」，骨架 CURRENT.md 的「agent-kit 的 `skills/project-starter`」（agent-kit 里没有 `skeleton/`）。

## 0.2.1 - 2026-11-18（7e4f99b，#103）

- 改动：建 GitHub 仓库默认建公开仓库（常浩 11-18 定）。

## 0.2.0 - 2026-11-07（59d8a40，#50）

- 新增：骨架 `check-rules.mjs` 加 G-07 来源校验、G-08 `set -u` 可选变量两条规则。

## 0.1.0 - 2026-10-27（48e5ed7）

建立 my-skills 仓库时迁入：协作规矩（AGENTS 入口与导航表、LESSONS、交接模板与格式测试、防伪造五条、通用规则检查）和 Matt Pocock 开发流程两层骨架。
