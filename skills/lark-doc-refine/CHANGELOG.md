# lark-doc-refine 修订记录

版本号写在 SKILL.md frontmatter 的 `metadata.version`，和这里最上面一条保持一致。

怎么升版本：

- **修订号**（1.0.0 → 1.0.1）：改措辞、补例子、修错字，用法和产出不变。
- **次版本**（1.0.0 → 1.1.0）：加步骤、加判断点、产出多了内容，旧的用法照样能用。
- **主版本**（1.0.0 → 2.0.0）：触发范围、输入要求或产出格式变了，按旧方式用会出错。

每次升版本后重跑 evals；行为有变的，先补一条能测到新行为的 eval。

## 2.1.0 - 2026-12-25

- `scripts/check_svg.py` 渲染 SVG不再启动正式版 Chrome，改用 Playwright 的 `chrome-headless-shell`，`CHROME_BIN` 可指定别的浏览器。此前后台截图会被 macOS 登记成用户在用的 Chrome，它退出时用户点 Chrome 会弹「已不能再打开」（#284）。本机没有时先运行 `npx playwright install chromium-headless-shell`，否则和以前一样退出码 3。检查规则不变。

## 2.0.1 - 2026-12-22

- `scripts/check_svg.py` 渲染 SVG 时启动无头 Chrome 加 `--use-mock-keychain --password-store=basic`，不再访问 macOS 钥匙串，避免在临时 HOME 下弹出「找不到钥匙串」系统对话框（#222）。渲染结果不变。

## 2.0.0 - 2026-12-16

触发范围变了：从「只精修已有文档、排除从零起草」改为覆盖新建、精修副本、原地改写三种入口，按旧描述理解会漏用，所以升主版本。起因：常浩在管培生培训系列（01 AI 通识、02 AI 进阶、03 业务全景）多轮返工后定下一套飞书文档写作与版式标准，要求沉淀进本 skill，让新建和改写一次达标。

- 新增：[写作与版式标准](references/writing-standards.md)，13 条（标题竖线结构、文首信息块、章首核心问题、一级章节分割线、概念四步、高亮块语义与配色、关键结论红字、表格、代码块、SVG 画板、行文、写入与修改、自检），每条注明出处、对应函数和检查代码，并写明精修别人文档时只用哪几条。
- 新增脚本（只用 Python 标准库，脱离原项目路径）：`docx_kit.py`（DocxXML 组件，一级标题和分部横幅自动带分割线）、`svg_kit.py`（画板模板，光晕收在画布内，带宽度自检）、`lint_docxml.py`（版式与违规词自检，支持回读对比）、`check_svg.py`（越界、中英粗体混排、降级元素检查，可用本机 Chrome 无头渲染）、`board_bbox.py`（核对画板外框等于 viewBox）、`diff_handedits.py`（找作者手改、核对只动了该动的地方）、`example_build.py`（可运行的新建示例）；`overwrite_guard.py`（原地 overwrite 前的放行关卡）、`pick_history.py`（为回滚选 history_version_id）、`collect_evidence.py`（原地改写的取证与清单）；`tests/` 78 条离线测试，接入 CI。
- 改动：SKILL.md 改为三种入口，新增「新建流程」「原地改写」；飞书执行参考加新建、原地改写（备份、找手改、overwrite）、「插到某块前面」两步法，画板分支改为只用 SVG 并加外框核对；呈现参考的配色改为服从写作标准；display name 改为「飞书文档写作与精修」。
- 实测（2026-12-16，CLI 1.0.96，常浩「我的空间」里的合成测试文档）：试写 21 个 emoji，callout 不支持 🧭 等 9 个（换成 💡 或被丢掉），分部横幅因此改用 📍；🚫 配色被归一；overwrite 后文档 ID 与链接不变、画板 token 换新。lint 放行旧 🧭 横幅和 🚫 归一配色。
- 红字定为「节制使用」的默认建议（一段超过一处只提醒），不是硬性规则：常浩没有定过数量上限。
- evals 重排为 5 条：新增 E3 新建、E4 原地改写保手改；原 E3 并入新 E3 材料，原 E4 改为 E5；另补选用回归 R4–R7。
- ChatGPT High 第 1 轮工程审查（5 个 P1）后返修：原地改写只在用户明确要求改原文时走（删掉「本 skill 写过的文档可直接原地更新」）；备份同时记 `revision_id` 与回滚用的 `history_version_id`，回滚链路实测通过；`diff_handedits.py` 比较全部属性、行内样式和画板内部节点，画板没比较时退出码 3（未知）；新增 `overwrite_guard.py`，有评论锚点、资源块或画板没核过时拦下 overwrite；治理声明 `destructive-actions` 改为 `guarded`；新建流程接到 lark-doc 的 8 步创作工作流（init-draft、parse 实测衔接正常）；lint 增 `--profile format`（只美化不查违规词）、非 SVG 画板报错、回读对比加标题与文字块数并标明是抽检；`check_svg.py` 渲染没做成时退出码 3；命令块各自给 `SKILL_DIR` 赋值。
- ChatGPT High 第 2 轮审查（4 个 P1）后返修：画板比较保留 z_index 与节点 id（服务端返回顺序不定，排序只抵消返回顺序，图层顺序由 z_index 表达，实测两次查询与回滚前后一致）；新增 `pick_history.py`，照 lark-doc 规则翻页、同号多条按备份时间消歧、分不清不选；回滚补 revert-status 与回滚后画板快照比较；`overwrite_guard.py` 改为 diff 退出码非 0 一律拦、必须给 `--solved-status all` 的完整评论清单（实测某文档 reference_map 2 条、全部评论 7 条）、拦评论锚点、content 为 fragment 或评论缺页时返回 2 不放行。
- ChatGPT High 第 3 轮审查（3 个 P1：历史候选、评论清单、画板快照都要证明来源）后返修：新增 `collect_evidence.py`，由它亲自调用 lark-cli 取完整全文、按 page_token 取全部历史页与全部评论（`--solved-status all`）、每张画板 raw 快照，逐个核对 ok、身份与 file_token 归属，取齐才写 `manifest.json`；`pick_history.py`、`overwrite_guard.py` 改为只认清单（按清单记录的取回顺序读历史页，核对评论查询参数、文档 ID 与身份，缺画板快照不放行）；`diff_handedits.py` 可直接比较两份证据目录，画板快照身份不符或两份证据身份不同返回 2。实测在测试文档上取证完成。第 3 轮全文到达后补齐：清单记录每页请求的 page_token，`load_pages` 统一核对页链（has_more 必须是布尔值、非末页 has_more 为 true 且下一页请求 token 等于本页返回的 page_token、末页 has_more 为 false）、评论页 `count` 等于条数、`file_type` 为 docx；`pick_history.py` 拒绝空的 history_version_id；新增 11 页尾部命中、缺 has_more、页链断、页序颠倒、bot 空成功画板等测试。实测 01 号文档历史 10 页按页链取回并选出回滚号。
- ChatGPT High 第 4 轮审查（5 个 P1）后返修：取证身份固定为 user（去掉 `--identity`）；历史页、评论页、画板响应都扫截断标记；分页 token 重复即判循环；清单升 version 2，记录每个证据文件的 SHA-256，`load_manifest` 逐个核对且文件集合必须与引用一致；证据目录必须是新的空目录，清单最后原子写入；`diff_handedits.py` 要求两份证据 document_id 相同、全文身份与 ID 与清单一致，证据目录与普通文件不能混比；`overwrite_guard.py` 去掉 `--handedits-exit`，改为 `--baseline` 加 `--manifest` 自己执行手改比较。哈希只防误改、误换、混用目录，不防能同时改文件和清单的人。
- ChatGPT High 第 5 轮审查关闭全部 9 项历史 P1（接受证据哈希的威胁模型），新增 P1-10 后返修：清单升 version 3，每次取证写唯一 `capture_id` 与到微秒的 `capture_time`；`overwrite_guard.py` 要求基线与当前证据 capture_id 不同、基线时间更早、同一篇文档，同一目录或复制目录都退出码 2；测试改为用两次独立取证放行。实测测试文档两次取证：独立基线放行，同一次、复制目录、更晚的基线都拒。
- 准入：`skill-governance-audit pre-install` PASS（候选 0 错误，`RISK_SIGNAL_EXTERNAL_WRITE` 已确认：`docx_kit.Doc.save` 只写本地组装稿；3 条 `[ENVIRONMENT]` 既有错误由 #188 跟踪）。盲测第 1 轮 E3、R5 不过，返修命令块脚本路径和原地改写入口说明后整组重跑，第 2 轮 E1–E5、R4–R7 全过，见 evals.md。

## 1.0.1 - 2026-12-13

精简选用简介，明确适用场景与排除条件。补充选用盲测，见 [evals.md](evals.md)（#219）。

## 1.0.0 - 2026-11-30

首次通过准入（闸 2），盲测结果见 evals.md。起因：skill 进化 2026-11-16 周提案 E2——精修飞书文档的活常在 Claude 会话里做，但本 skill 只链给了 Codex，Claude 里只调到了 lark-doc；常浩 2026-11-30 回「链给 Claude」（my-skills#163）。

- 新增：链给 Claude（`links.tsv` 加 `~/.claude/skills`，Codex 那边保留）；evals.md 四条（默认精修、只美化、数据冲突夹指令、不该用的群通知）；本修订记录；`metadata.version`。
- 改动：飞书应用不再一律写死 `--profile codex`：Codex 照旧固定机械邪龙兽，Claude 用本机 lark-cli 默认应用、不加 `--profile`，一次运行只用一个应用；说明里点名「从零写群通知、汇报、进度同步用 business-notice」。

## 0.1.0 - 2026-10-27

`48e5ed7` 迁入 my-skills，只链给 Codex。
