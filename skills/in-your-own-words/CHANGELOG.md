# in-your-own-words 修订记录

版本号写在 SKILL.md frontmatter 的 `metadata.version`，和这里最上面一条保持一致。升版本规则见 `templates/CHANGELOG.md`；每次升版本后重跑 evals。

## 1.0.2 - 2026-12-23

- 改措辞：平时每轮写「我的理解」「三问」的规则和复述钩子 2026-12-23 已拆（agent-kit#314），「和平时的区别」改成现在的做法，三问不再指向别处的同一套。复述内容和停下等确认不变，没有重跑盲测。

## 1.0.1 - 2026-12-22

- 改措辞：三处「全局规则第 13 节」改指 Claude 的复述钩子（agent-kit `hooks/restate-guard.mjs`）和 Codex 全局指令「先校准问题」一节。全局第 13 节 2026-12-12 已删（agent-kit#272，本次 #209）。三问内容和用法不变。

## 1.0.0 - 2026-12-01

首个准入版本：闸 2 的审计、盲测、审查三件都过并合并激活后才算通过准入；盲测结果见 evals.md，审计结果和审查结论见 my-skills#182（my-skills#176）。改编自 poteto（Lauren Tan）pstack 的同名技能（cursor/plugins，MIT，许可证原文见 LICENSE）；常浩 2026-12-01 选定收编。

- 新增：改编版。说明和输出改成简体中文，第 0 节或正文写明常浩的本机约定（先查坑、规则文件先问、结论词、证据位置、凭据），只手动调用（`disable-model-invocation`、Codex 的 `allow_implicit_invocation: false`），frontmatter 记出处。
- 改动：复述里的分析换成全局规则第 13 节的三问（目标还是手段、原因还是症状、更值得解决的问题），那边改了这里跟着改；结尾按钮「对，开始」。
- 去掉：原版的英文输出格式。
- 盲测 2 轮：第 1 轮 E3 不过，补了一句后整组重跑全过，记录见 evals.md。
