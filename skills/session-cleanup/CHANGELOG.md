# session-cleanup 修订记录

版本号写在 SKILL.md frontmatter 的 `metadata.version`，和这里最上面一条保持一致。升版本的规则见仓库 `templates/CHANGELOG.md`。

## 1.0.0 - 2026-11-30

首次通过准入（闸 2），盲测结果见 evals.md。立项 my-skills#160，起因是 skill 进化 2026-11-23 周提案 N1：一周两次清会话腾内存，第一次只看 PR 合没合就归档，误收了停在「等你」的会话。

- 新增：`scripts/session_cleanup.py`，`plan` 按会话状态分档（复用 decision-inbox 的扫描读状态），`mem` 测 Claude 相关进程的内存、交换和压缩。
- 新增：worktree 里有没提交、没推送内容的会话不动（归档默认会清掉会话的 worktree）。
- 新增：合成样例 `tests/make_fixtures.py` 和 13 条单元测试；evals 4 条（含一条不该用的）。
