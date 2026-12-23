# correct 修订记录

版本号写在 SKILL.md frontmatter 的 `metadata.version`，和这里最上面一条保持一致。升版本规则见 `templates/CHANGELOG.md`；每次升版本后重跑 evals。

## 1.0.1 - 2026-12-23

- 改措辞：去掉指向全局规则旧章节「分工与沟通」的半句（agent-kit#314 起 Claude 那份没有这一节）。先问的范围不变，没有重跑盲测。

## 1.0.0 - 2026-12-01

首个准入版本：闸 2 的审计、盲测、审查三件都过并合并激活后才算通过准入；盲测结果见 evals.md，审计结果和审查结论见 my-skills#182（my-skills#176）。改编自 poteto（Lauren Tan）pstack 的同名技能（cursor/plugins，MIT，许可证原文见 LICENSE）；常浩 2026-12-01 选定收编。

- 新增：改编版。说明和输出改成简体中文，第 0 节或正文写明常浩的本机约定（先查坑、规则文件先问、结论词、证据位置、凭据），只手动调用（`disable-model-invocation`、Codex 的 `allow_implicit_invocation: false`），frontmatter 记出处。
- 改动：先查 agent-kit 和项目的 LESSONS，写过却没把关又犯了的算重犯；改规则文件、规则对照表先问常浩；例外的批准人是常浩；提交写「同类：」。
