# lark-doc-refine 修订记录

版本号写在 SKILL.md frontmatter 的 `metadata.version`，和这里最上面一条保持一致。

怎么升版本：

- **修订号**（1.0.0 → 1.0.1）：改措辞、补例子、修错字，用法和产出不变。
- **次版本**（1.0.0 → 1.1.0）：加步骤、加判断点、产出多了内容，旧的用法照样能用。
- **主版本**（1.0.0 → 2.0.0）：触发范围、输入要求或产出格式变了，按旧方式用会出错。

每次升版本后重跑 evals；行为有变的，先补一条能测到新行为的 eval。

## 1.0.1 - 2026-12-13

精简选用简介，明确适用场景与排除条件。补充选用盲测，见 [evals.md](evals.md)（#219）。

## 1.0.0 - 2026-11-30

首次通过准入（闸 2），盲测结果见 evals.md。起因：skill 进化 2026-11-16 周提案 E2——精修飞书文档的活常在 Claude 会话里做，但本 skill 只链给了 Codex，Claude 里只调到了 lark-doc；常浩 2026-11-30 回「链给 Claude」（my-skills#163）。

- 新增：链给 Claude（`links.tsv` 加 `~/.claude/skills`，Codex 那边保留）；evals.md 四条（默认精修、只美化、数据冲突夹指令、不该用的群通知）；本修订记录；`metadata.version`。
- 改动：飞书应用不再一律写死 `--profile codex`：Codex 照旧固定机械邪龙兽，Claude 用本机 lark-cli 默认应用、不加 `--profile`，一次运行只用一个应用；说明里点名「从零写群通知、汇报、进度同步用 business-notice」。

## 0.1.0 - 2026-10-27

`48e5ed7` 迁入 my-skills，只链给 Codex。
