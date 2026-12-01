---
name: correct
description: "「根除重犯」：找出 agent 在这个仓库里反复犯的错，按「架构 → 类型 → 带修法提示的检查 → 测试 → 最后才写文档」从高到低选能根除的那一层，每个新检查都要在一个真实的旧错误上跑红一次。常浩说「又是这个错」或打 /correct（Codex 里 $correct）时用。Adapted from poteto's pstack (MIT): find the mistakes agents keep repeating in this repo and make each one impossible."
disable-model-invocation: true
metadata:
  version: "1.0.0"
---

# Correct

## 0. 本机约定（常浩的项目；和下文冲突时以这一节为准）

- **先查已有的坑**：`grep` agent-kit 的 `LESSONS.md`（G-xx）和项目的 `docs/LESSONS.md`（L-xx）。已经写成文字、却没有任何检查把关、又犯了的，就是下文说的「重犯」，必须往上提一层。
- **规则文件先问**：要改 `AGENTS.md`、`CLAUDE.md`、`LESSONS.md`、agent-kit 的共用钩子或 `check-rules`，或新增命令，先按全局规则「分工与沟通」写清改什么、为什么，等常浩回话。项目里的架构、类型、检查脚本、测试属于代码改动，照常做。
- **例外要常浩批准**：下文的例外写在出问题的那一行旁边，带原因和到期日，批准人是常浩。
- **提交**：一类一个提交；修复类提交正文写「同类：搜了什么，命中几处，怎么处理」（提交钩子会查）。改了脚本跑项目全量测试（G-03），走项目自己的分支和合并流程。
- **跨项目成立的**：检查若对别的仓库也成立，提议收进 agent-kit（G-xx 或共用 `check-rules`），这属于改规则文件，同样先问。
- **规则表放哪**：下文「Keep the rule table」的表放在项目 `AGENTS.md` 或 `docs/LESSONS.md` 已有的位置，不另起文件。
- **回复用简体中文**：每一类写证据（哪几次、哪几个提交或纠正原话）、选了哪一层、为什么更高一层做不到。

The operator keeps correcting agents in this repo for the same mistakes. Change the repo so the next agent can't make them.

Assume every contributor is an agent that sees only the files it opened, copies the nearest example, and takes the shortest path that compiles. Design the repo so a change that looks right from one file is right for the whole repo.

## Find the mistake classes

First, read recent commits, reverts, review comments, agent instruction files, and comments that explain workarounds. Group the mistakes into classes. A class counts once it has happened twice.

## Fix each class at the highest level that works

1. **Eliminate it with architecture.** Give each piece of state one owner and each task one supported way. Hide internals so the wrong import fails. Replace hand-synced lists with one source of truth. Delete old ways and dead code an agent would copy.
2. **Enforce it with types so the bad state can't be written.** If bad code still compiles, add a lint or CI check whose error names the file, type, or function to use instead. If the pattern is already common, fail only when a change adds more.
3. **Test the behavior.** Fix or delete any test that still passes when the behavior it checks breaks, or that fails when only the internals change.
4. **Write docs or agent rules last, only for judgment calls.** Nothing fails when an agent skips them.

## Fix and prove

Then fix the most frequent classes now, one commit each. Prove each new check fails on a real past mistake. Run the same command locally and in CI. Exceptions go on the offending line with a reason, an expiry date, and a human's approval.

## Keep the rule table

Last, keep a table in the agent instruction file that pairs each rule with what enforces it. When the operator corrects you, fix the mistake and add the rule. If the rule was already there and nothing enforces it, that's a repeat, so fix it at the highest level in the same change. Drop a rule once its mistake can't happen.

**Reply:** each class with its evidence, the level you picked, and why a higher level didn't work.
