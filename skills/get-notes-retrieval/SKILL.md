---
name: get-notes-retrieval
description: "仅在明确点名时只读检索 GET 笔记、会议原话和转写。先核共享权限合同，不主动补查。"
metadata:
  version: "2.0.0"
  governance:
    network: required
    external-writes: none
    destructive-actions: none
    credentials: required
    dependencies:
      - python3
      - certifi
---

# GET 笔记只读检索

仅处理明确要求查询 GET 的任务。Codex 中点选本技能或输入 `$get-notes-retrieval`。未要求查 GET 时，即使提到 GET、询问会议原话或缺少决策依据，也不查 GET 或其镜像。只用已给材料，缺证据就说明。已批准且仍有效的自动化合同明确指定 GET 时，限合同约定范围。

每次搜索、读详情、查增量或探测连接前，先执行[路觅 Skills 权限合同](/Users/nat/.agents/lumiedu-permission-contract.md)。可信上下文无法验证本人身份时，在调用脚本前停止。点名不代替身份核验。

脚本使用 Python 3，缺少 `certifi` 时使用系统 TLS 信任库。凭据只从 macOS Keychain 或进程环境读取，不写入参数、输出、日志、Skill、AGENTS.md 或飞书。

## 固定入口

将包含本 `SKILL.md` 的目录解析为 `<skill-root>`，使用其中的只读脚本：

```bash
python3 "<skill-root>/scripts/get_notes.py" <command>
```

## 实时答疑

1. 在点名范围内复用已有证据。需要查原件时，用会议主题、对象和关键动作检索，先取 3—5 个片段。核实原话才读命中笔记的转写，只取必要部分。
2. 证据不足且会改变判断时，说明要核实的缺口后补查。证据已足、剩余缺口不影响结论或没有新进展时停止，标明不确定性。
3. 区分会议事实、明确判断、讨论假设、个人观点与待办。只标实际读过的 `get:<note_id>`，来源为 `get_reference`，不写入 `stable_context`，不覆盖正式口径。

按需选择以下只读命令。

```bash
# 实时答疑起步：先取有界片段，按证据缺口决定是否补查
python3 "<skill-root>/scripts/get_notes.py" search --query "<自然语言问题>" --top-k 5 --detail-top 0

# 核对关键原话或上下文时读取相关笔记；query 用于抽取相关片段
python3 "<skill-root>/scripts/get_notes.py" detail --id "<note_id>" --query "<当前问题>"
```

输出是有界 JSON；成功与失败路径都会递归脱敏 API Key、Client ID 和 URL 查询参数，不包含音频签名地址或写操作。

## 授权增量复盘

仅在当前任务或有效自动化合同点名 GET 增量复盘时使用。GET API 为主，Obsidian 镜像只作回退。

```bash
python3 "<skill-root>/scripts/get_notes.py" changes --after "<最后成功时间>"
```

- 对返回的新增或更新笔记先看标题、标签和时间，只精读与当前复盘范围相关的笔记。
- 只有返回 `status: ok`、`truncated: false`、`cursor_advance_allowed: true` 且本阶段处理完成时才可推进 GET 游标。`status: partial` 或 `truncated: true` 时提高安全批次上限并补跑，期间不得推进游标。
- GET API 阶段失败时不得推进 GET 游标；可读取 Obsidian 镜像补充本次分析，但必须记录为降级运行。
- API 与 Obsidian 同时不可用时，跳过 GET 阶段并保留游标，不制造“无新增”结论。
- 能否进入任何正式页由目标工作流的来源适用性与共享权限合同共同决定；本 Skill 不执行写入。

## 降级与安全

- API 429、配额或网络失败：最多按脚本内置退避重试；仍失败则使用 Obsidian 只读镜像并标记降级。
- 不调用新建、更新、删除、标签修改、知识库修改、分享或上传接口。即使 Key 拥有这些权限，本工具也没有对应代码路径。
- 不把 GET 原始转写整篇写入飞书；只提炼稳定、相关、最小必要知识。
- 不把私人闲聊、个人评价、绩效、学生隐私、候选人信息、联系方式或密钥带入回答或正式知识库。
- 正式知识与 GET 冲突时，保留冲突并给条件性判断，不静默选边。

明确要求检查连接时才用以下命令。

```bash
python3 "<skill-root>/scripts/get_notes.py" doctor --probe-query "管培生"
```

该命令只输出连接、配额和命中数量等安全指标，不输出笔记正文。
