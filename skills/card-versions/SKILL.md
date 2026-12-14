---
name: card-versions
description: 在飞书私聊里预览多版卡片，逐张回读，选中后只改一版。用于卡片新样式或改版。网页三版交 three-versions，单发消息交 lark-im，写通知、只要一版或内容未定时不用。
metadata:
  version: "1.0.0"
  governance:
    network: required
    external-writes: required
    destructive-actions: none
    credentials: required
    dependencies:
      - python3
      - lark-cli
---

# 飞书卡片预览

1. 先看这张卡的拼装代码、最近一次卡片及项目 docs/DECIDED.md。保留已定尺寸、标题、字段和措辞。内容未确定先对文字。必须改定稿部分时先确认。网页走 three-versions。只发本人明确要看的预览，禁止群发、业务投递、替别人操作。
2. 默认出方案 A、B、C，每版一张。让信息组织和回复方式有实质区别，不能只换颜色。优先复用现有卡片零件，只用准许私发的内容，样例标明测试。保存独立 JSON 到同一项目私有证据目录，不改正式卡片或发送记录。支持静态 2.0 卡片子集，按钮会在发送副本中禁用，不能把按钮写成真实审批入口。
3. P 指本技能 scripts/card_preview.py。用受信的本机 CLI，不能用项目提供的同名程序或改搜索路径。逐次核实本次本人明确点名的内容和发送范围。正式环境只认本人 NVM 目录下的 @larksuite/cli 安装入口，找不到就停。先检查并演练。dry-run 仅在本地预览标题，doctor 单独核实在线身份。

    python3 -B "$P" check A.json B.json C.json
    python3 -B "$P" send --card A.json --card B.json --card C.json --out evidence --dry-run
    python3 -B "$P" doctor

4. 只在本人明确要私发且检查通过时，把上面的 --dry-run 换成 --send-to-self。只用亚古兽-Hermes bot。由本机 agumon 的两份发送脚本交叉确认本人，核对 CLI 应用、本人绑定及其可用状态、线上机器人名称。无授权、缺身份、测试或离线场景均不得实发。不得切账号、读密钥、申请新权限或找其他人代发。两端采用同一条亚古兽路由。
5. 保留 check 输出或在回复中报告检查结果。每张按消息号、私聊、卡片类型、精确标题回读。有会话类型时只接受 p2p。分别记载发送和回读内容摘要，飞书可能转换正文，不能据标题判断全文一致。证据在同一 --out 下的 card-preview.jsonl。重复批次 cached 只代表历史回执。失败或不确定立即停，先查记录和飞书，不能换目录、换标签或换批重发。目录被移动或历史缺失时不能保证排重。只报实际通过的张数，不代判观感或本人已读。
6. 给出差别表、推荐及原因，说明按钮无效和示例数据，请本人选。甲乙丙旧版分别对应 A/B/C。选定后只改选中那版，带修订号时一次只发一张，用 --label B·二。全否且有修改意见就按意见改一版，没说原因先问。

## 选后交接

只选了方向、仍要修改时不登记、不改正式代码。回复必须把下面三项说全，方便本人知道确认会带来什么后果。

- 只发了哪一版，改了什么，回读结果和按钮限制。
- 明确确认定稿后，将在 docs/DECIDED.md 登记日期、选定内容、本人原话、预览消息号和基线卡片 JSON 路径。
- 定稿后按项目流程开单、走分支与 PR 改正式代码，补相应快照测试。登记和代码落地分开核验。
