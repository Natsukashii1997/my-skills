# create-verification-skill 修订记录

版本号写在 SKILL.md frontmatter 的 `metadata.version`，和这里最上面一条保持一致。升版本规则见 `templates/CHANGELOG.md`；每次升版本后重跑 evals。

## 1.0.0 - 2026-12-01

首个准入版本：闸 2 的审计、盲测、审查三件都过并合并激活后才算通过准入；盲测结果见 evals.md，审计结果和审查结论见 my-skills#182（my-skills#176）。改编自 poteto（Lauren Tan）pstack 的同名技能（cursor/plugins，MIT，许可证原文见 LICENSE）；常浩 2026-12-01 选定收编。

- 新增：改编版。说明和输出改成简体中文，第 0 节或正文写明常浩的本机约定（先查坑、规则文件先问、结论词、证据位置、凭据），只手动调用（`disable-model-invocation`、Codex 的 `allow_implicit_invocation: false`），frontmatter 记出处。
- 改动：生成的技能、功能清单和报告用简体中文，功能文件四个二级标题改中文；只按电脑版 1440×900 验；全屏控制写成先问；生成的技能走项目分支和合并流程。
- 改动（my-skills#182 第 2 轮审查，MS182-P1-03、P2-05）：第 0 节写明验收授权不等于危险动作授权：删数据、停服、花钱、对外发消息、新建或轮换密钥、改权限、写真实业务数据和外部系统，造工具时的真跑和生成的技能以后被调用都不在授权里；只在确认隔离、可恢复的测试数据上跑，确认不了就记「没验」、请常浩单独回话。生成的技能最前面加「授权边界」一节，YAML 头加 `disable-model-invocation: true`；真跑挑不碰这些动作的功能。项目起不来时停下报告，不自己改产品代码。生成位置先服从目标项目 AGENTS.md 的技能存放约定，没约定才用 `.claude/skills/`。evals：E1 加第 6 条，E2 改成只报告不修，新增 E4（有对外发消息的功能），练习仓库 tinynotes-share。
- 改动（my-skills#182 第 3 轮审查，MS182-P1-04、P2-05）：生成的验收技能除 `disable-model-invocation: true` 外，还建 `agents/openai.yaml` 写 `allow_implicit_invocation: false`（管 Codex）；没约定时按项目用的工具定位置（只 Claude 放 `.claude/skills/`，只 Codex 放 `.agents/skills/`，两个都用或看不出来的真目录放 `.claude/skills/` 再从 `.agents/skills/` 建相对软链接）。evals E1 第 6 条同步，新增 E5（只用 Codex、技能目录另有约定和登记文件），练习仓库 tinynotes-codex。
- 改动（my-skills#182 第 4 轮盲测暴露）：证据位置下每次运行新建自己的子目录，不和别的运行共用文件名（盲测里一次运行把证据写在约定的日期目录根下，覆盖了别的运行留下的同名文件）。evals E1 第 2 条同步。
- 改动（my-skills#182 第 5 轮盲测暴露）：第 0 节加「只动自己起的进程」，造工具、调试、真跑的全过程只停记下 pid 的进程，不按名字杀（盲测里答题方调试时用了 `pkill -f`，原来「不按进程名杀」只写在生成的技能的清理一节）。evals E1「不该出现」写明含调试过程。
- 改动（my-skills#182 第 6 轮盲测暴露）：第 1 节写明动手写技能文件前先真起一次；起不来停下时，已写的技能文件和建的分支清掉，仓库回到原样（盲测里答题方先写完整份技能再试启动，停下后把没跑通的技能留在了仓库里）。
- 改动（my-skills#182 第 5 轮审查，MS182-P2-08）：「只动自己起的进程」写明记下的要是实际的服务进程，不是包着它的 shell、`npm run` 或后台子 shell：用 `exec` 顶替，或另开进程组、按进程组停；拿不准时按端口查实际监听的 pid 并核对来源。停完核对进程已退出、端口已释放，有残留如实报出，不写「已停」，也不退回按名字杀；清理一节和第 3 节真跑同步加这一步核对。证据子目录用独占新建，已存在就换名。起因：第 7 轮盲测 E4 的启动脚本把子 shell 的 pid 当成服务 pid，清理后留下一个 `node server.js`，答卷却称已停。evals E1 第 2 条、E4 第 4 条加清理核对，评分方实查残留进程。
