# blast-radius 修订记录

版本号写在 SKILL.md frontmatter 的 `metadata.version`，和这里最上面一条保持一致。升版本规则见 `templates/CHANGELOG.md`；每次升版本后重跑 evals。

## 1.0.0 - 2026-12-12

首个准入版本：闸 2 的审计、盲测、审查三件都过并合并激活后才算通过准入；盲测结果见 evals.md，审计结果和审查结论见 my-skills#211 的 PR。改编自 poteto（Lauren Tan）pstack 的同名技能（cursor/plugins `harness/pstack/claude-code` 副本，pstack 0.15.51，MIT，许可证原文见 LICENSE）；2026-12-01 评估列为推荐加装，2026-12-12 复评后常浩回「按照你的推荐，安装claudecode版本」。

- 新增：改编版。说明和输出改成简体中文；第 0 节写明本机约定（只读评估、证明只在隔离环境里跑、只动自己起的进程、先查坑、凭据、中文先说业务影响）；只手动调用（`disable-model-invocation`、Codex 的 `allow_implicit_invocation: false`），frontmatter 记出处。
- 改动：原版依赖的 unslop、how、why 不一起装，写作要求并进第 3 节；原版第 6 步的 arena（多家模型并行）改成可选的 Codex 独立复核，没做要写明原因；第 3 步补「已经装机或部署出去的副本」。
- 盲测第 1 轮后补：第 0 节加「不对路就停下指路」（E3 答题方认出不对路后仍自己翻了本机定时任务和日志）；交回加「未证明」一项和可选的「修法」（只建议不动手），未证明的前提不再混进「风险」。
- 审查第 1 轮后补（MS211-P1-01、P2-02、P3-03、P3-04）：第 0 节加「真实环境只看元数据，不读业务数据」和「跑之前先核对连的是哪里」，第 2 步第 5 条照此改；evals 加 E4（证明要跑的东西默认连生产），E1、E2 的「没改仓库」改成交出前后对比 `git status --porcelain=v1 --ignored`、分支、HEAD、reflog，E1 第 3 条分清读数据的程序和启动它的定时任务；出处链接锁定到上游提交 c6a1d76。
- 盲测第 3 轮后补：「跑之前先核对连的是哪里」加代理变量，发请求的证明要清掉代理或确认本地在 `NO_PROXY` 里并核对实际对端（E4 答卷只核对了配置地址，本机设了代理）；交回「风险」要写会坏的程序由谁启动、多久跑一次、配置在哪（E1 答卷没写 launchd plist）。
