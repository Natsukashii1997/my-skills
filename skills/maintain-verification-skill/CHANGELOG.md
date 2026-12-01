# maintain-verification-skill 修订记录

版本号写在 SKILL.md frontmatter 的 `metadata.version`，和这里最上面一条保持一致。升版本规则见 `templates/CHANGELOG.md`；每次升版本后重跑 evals。

## 1.0.0 - 2026-12-01

首次通过准入（闸 2），盲测结果见 evals.md（my-skills#176）。改编自 poteto（Lauren Tan）pstack 的同名技能（cursor/plugins，MIT，许可证原文见 LICENSE）；常浩 2026-12-01 选定收编。

- 新增：改编版。说明和输出改成简体中文，第 0 节或正文写明常浩的本机约定（先查坑、规则文件先问、结论词、证据位置、凭据），只手动调用（`disable-model-invocation`、Codex 的 `allow_implicit_invocation: false`），frontmatter 记出处。
- 改动：子 agent 直接写成 Claude Code / Codex 的用法；三种结论改中文（干净 / 有修正 / 卡住）。
- 去掉：原版给 Cursor 名字做对照的 claude-code-adapter.md（本版已直接写成本机用法）。
- 盲测 2 轮：第 1 轮 E3 不过，补了一句后整组重跑全过，记录见 evals.md。
