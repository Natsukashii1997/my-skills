# maintain-verification-skill 修订记录

版本号写在 SKILL.md frontmatter 的 `metadata.version`，和这里最上面一条保持一致。升版本规则见 `templates/CHANGELOG.md`；每次升版本后重跑 evals。

## 1.0.0 - 2026-12-01

首个准入版本：闸 2 的审计、盲测、审查三件都过并合并激活后才算通过准入；盲测结果见 evals.md，审计结果和审查结论见 my-skills#182（my-skills#176）。改编自 poteto（Lauren Tan）pstack 的同名技能（cursor/plugins，MIT，许可证原文见 LICENSE）；常浩 2026-12-01 选定收编。

- 新增：改编版。说明和输出改成简体中文，第 0 节或正文写明常浩的本机约定（先查坑、规则文件先问、结论词、证据位置、凭据），只手动调用（`disable-model-invocation`、Codex 的 `allow_implicit_invocation: false`），frontmatter 记出处。
- 改动：子 agent 直接写成 Claude Code / Codex 的用法；三种结论改中文（干净 / 有修正 / 卡住）。
- 去掉：原版给 Cursor 名字做对照的 claude-code-adapter.md（本版已直接写成本机用法）。
- 盲测 2 轮：第 1 轮 E3 不过，补了一句后整组重跑全过，记录见 evals.md。
- 改动（my-skills#182 第 2 轮审查，MS182-P1-03、P2-05）：真跑前先对照授权边界，删数据、对外发消息、写真实业务数据等步骤只在隔离已确认的测试数据上跑，确认不了的记「没验：待授权」、攒到最后请常浩单独回话；验收技能缺授权边界算说明过期。找目标时按项目的技能存放约定找。真跑守则第 2 条写明每次驱动都把本轮证据存到验收技能写明的位置（盲测 E1 答题方只跑不存）。对账时漏掉的入口要写出源码位置（文件加行号或路由、处理函数名），只在 README 里看到的不算（盲测 E1 连续两轮只写到文件或只引 README）。evals 新增 E4（清单里有对外发消息的功能），练习仓库 tinynotes-share-maint。
- 改动（my-skills#182 第 3 轮审查，MS182-P1-04）：验收技能缺 Claude 或 Codex 的显式调用限制（`disable-model-invocation`、`agents/openai.yaml` 的 `allow_implicit_invocation: false`）算说明过期，补上；能改的范围加上 `agents/openai.yaml` 和项目登记这个技能的那一行；找目标也看 `.agents/skills/`。evals E1 加第 6 条。
- 改动（my-skills#182 第 4 轮盲测暴露）：验收技能写的证据位置会让多次运行共用文件名、互相覆盖的，算说明过期。evals E1 第 4 条同步。
- 改动（my-skills#182 第 5 轮审查，MS182-P2-08 同类）：真跑守则第 3 条加：每次清理后核对本轮起的进程已退出、端口已释放，停到实际的服务进程；验收技能的清理会留下服务进程（例如只记了包装 shell 的 pid）的，算说明过期修掉；有残留如实报出。evals E1 第 4 条加清理核对，评分方实查残留进程。
- 改动（my-skills#182 第 8 轮盲测暴露，create 同类）：真跑守则第 3 条加：只删本轮自己建的临时文件和目录，不删共用的上级目录，证据不管是谁留的都不删。
- 改动（my-skills#182 第 8 轮盲测暴露，E4）：第 6 步加：有功能记了「没验：待授权」时，其余证明过的修正（含补授权边界、改说明）照常提交、开合并请求，不等授权；待授权项在报告和合并请求正文里单列。
- 改动（my-skills#182 第 6 轮审查，MS182-P2-13）：evals E1 加场景：证据位置里预先放一个别的运行留下的子目录，判定标准加「它还在、内容没变」，评分方实查。技能正文不变（真跑守则第 3 条已写明证据不管是谁留的都不删）。
