# skill-evolution 修订记录

版本号写在 SKILL.md frontmatter 的 `metadata.version`，和这里最上面一条保持一致。

## 1.1.1 - 2026-12-06

- 修复（my-skills#190，同 session-retro 0.5.0）：和 session-retro 共用的目录遍历不再吞掉列目录的错，读不了的目录记进 `dirs_unreadable`；这里的覆盖缺口列表同步加上这一项，否则这类缺口会被当成完整扫描。默认会话目录改用 session-retro 的 `default_roots`，不再各写一份。覆盖缺口名单改用 session-retro 的 `GAP_KEYS`（另加 `roots_missing`），补上原来漏掉的 `records_without_timestamp`：解析时跳过的没有时间的记录，原来不算缺口（my-skills#191 审查 MS191-P2-04）。读会话文件改用 session-retro 的 `open_pinned`：先固定所在目录、核对身份，再从它打开文件，解析和找 skill 调用两次都读这一个文件；目录途中被换掉（含换走又换回）的记缺口（同 session-retro，MS182-P1-05）。测试加 3 条。

## 1.1.0 - 2026-12-01

借鉴 poteto（Lauren Tan）pstack 的 reflect、automate-me（my-skills#176，常浩 2026-12-01 回「规则全部按推荐」，评估报告「要你定的 · 二」第 24 条）。加了判断点，旧用法照样能用，升次版本。

- 新增：看现有 skill 的反馈时，每个 skill 只看它上次修改以来的会话（`git log -1` 取时间），改之前的反馈多半已修过。
- 新增：筛选标准：只留半年后仍成立、会改变以后做法的；提交号、版本号、次数写进依据，不写进建议原文；新 skill 候选多过一道「半年后还会做」。
- 新增：evals E2 加第 7 条判定。
- 改动：提案开头交代用的窗口（盲测第 1 轮 E2 暴露）。
- 盲测 3 轮：第 1 轮 E2 不过，改后重跑 E2、E3 通过；按 #182 审查又整组重跑 E1～E3（E1 读真实一周会话）全过，见 evals.md。

## 1.0.1 - 2026-12-01

session-retro 0.4.0 已能读 Codex 压缩后的记录（my-skills#145），去掉本 skill 自己数 `.zst` 的补丁。

- 改动：`scan` 不再自己把窗口内的 `.jsonl.zst` 数成缺口，压缩记录照常读进会话清单；`codex_zst_unread` 只在本机既没有 Python 3.14 的 `compression.zstd`、也没有 `zstd` 命令而真没读到时出现，名字不变。
- evals 未重跑：只改了脚本内部，用法和产出格式不变；`tests/` 里补了「压缩记录能读到、不报缺口」和「解压工具都没有时仍报缺口」两条。

## 1.0.0 - 2026-11-28

首次送准入（闸 2），盲测结果见 evals.md。立项见 #144：常浩点名要每周复盘「哪些事该做成 skill、现有 skill 怎么改」。

- 新增：`scan` 把一个时间窗口（默认上一个自然周）的会话整理成会话清单和 skill 使用表；解析、脱敏、认真人原话复用 session-retro 的脚本。
- 新增：`check` 查提案的六个节、缺口、会话编号、必填项、「可立项」的依据（至少两次）、成熟度和推荐是否一致、条数上限（7）。
- 新增：新 skill 候选的四问和「该做成什么」对照表；现有 skill 的五种使用问题；提案格式。

送准入前按盲测第 1 轮打分方的意见改过一轮（记录见 evals.md）：会话编号从 `S01` 改成 `H01`（和 session-retro 信号里的 `S1` 分组撞号）；会话清单带上 skill 调用和后续发话的行号；窗口之后才建的 skill 单列；`check` 加查六个节、缺口、成熟度和推荐；提案格式的示例换了场景（原示例和 E2 的答案几乎一样）。
