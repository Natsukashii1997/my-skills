# maintain-verification-skill 修订记录

版本号写在 SKILL.md frontmatter 的 `metadata.version`，和这里最上面一条保持一致。升版本的规则见 my-skills `templates/CHANGELOG.md`。

## 1.0.0 - 2026-12-01

首次通过准入（闸 2），盲测结果见 evals.md。

- 新增：改编自 poteto（Lauren Tan）pstack 的同名技能（cursor/plugins 仓库，MIT 许可，许可证原文见 LICENSE）。
- 改动：说明和输出改成简体中文或加「本机约定」一节，套上常浩的全局规则（先问清单、结论五词、证据位置、只做电脑版等）；只在点名时调用（Claude 侧 `disable-model-invocation`，Codex 侧 `agents/openai.yaml` 关掉隐式调用）。
