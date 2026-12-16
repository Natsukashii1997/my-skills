# 飞书执行参考

进入文档读写阶段时读取。命令块里用到脚本的，第一行都写 `SKILL_DIR=/本技能目录的绝对路径`，照抄时换成真实路径，单独复制一个块也能执行（主 SKILL.md 开头）。表达、模式和交付范围以主 `SKILL.md` 为准；写作与版式以 [writing-standards.md](writing-standards.md) 为准；本文件只规定原生操作路径。第 1–2 节是精修副本，第 3 节是新建与原地改写，两条路共用第 4–6 节。先读取已安装的 `lark-doc`、`lark-drive`；画板分支再读取 `lark-whiteboard`。本机这些技能位于 `/Users/nat/.agents/skills/`，路径变化时重新发现。

## 1. 身份与副本基线

所有命令用 `--as user`（个人授权）。应用按主 `SKILL.md`：Codex 固定 `--profile codex`（机械邪龙兽应用 `cli_aacf58ab61b85beb`）；Claude 用本机 lark-cli 默认应用，照抄下面的命令时去掉 `--profile codex`。一次运行只用一个应用。CLI 管理凭据；检查身份时仅提取 profile、App ID、identity、available、tokenStatus 等必要字段，日志不保留凭据。权限失败按当前应用处理，不换应用重试。

为本次操作准备独立本地工作目录。下面命令中的大写占位值替换为真实值；文件参数用该目录下的 `@./...` 或 stdin。

```bash
# 保存完整响应，包括 content、reference_map、document ID 与 revision。
lark-cli --profile codex docs +fetch --as user \
  --doc 'SOURCE_URL' --detail full > ./source.full.json

# 服务端复制到“我的空间”；Wiki URL 会解析到底层资源。
lark-cli --profile codex drive +copy --as user \
  --url 'SOURCE_URL' --name '原题｜优化版' \
  --folder-token my_space > ./copy.result.json

# 检查复制成功，记录响应 data.file_token / data.url，再回读副本。
lark-cli --profile codex docs +fetch --as user \
  --doc 'COPY_URL' --detail full > ./copy.before.full.json
```

完成条件：源文全文覆盖可核实，副本 URL/ID 已确认，副本完整快照已保存。`full` 仍需检查截断或 excerpt；长文继续按目录/章节补齐。资源与引用的核验使用完整 JSON，不能只保存正文。

- `my_space` 解析需对应 Drive 元数据权限；实际 scope 缺口以错误为准。原生复制失败时先解决复制条件。
- 旧版 `/doc/` 可用 copy 的 `--extra target_type=docx`，检查返回类型后再按 Docx 操作。
- 复制后的块 ID 以副本回读为准。媒体 token 可能变化；按资源类型、内容、位置、链接目标和可读性核验保留情况。评论、历史及分享关系以实际结果为准。
- 下文所有写命令的 `COPY_URL` 必须与已记录的副本 ID 对上；执行前核对一次。源文快照是语义依据，副本修改前快照是写入基线。

## 2. 最小操作与回读

```bash
# 改写文本块或一个可安全重建的容器；片段须符合其父容器语法。
lark-cli --profile codex docs +update --as user \
  --doc 'COPY_URL' --command block_replace \
  --block-id 'CURRENT_BLOCK_ID' --content @./fragment.xml

# 移动已有完整块序列，保留资源块本体。
lark-cli --profile codex docs +update --as user \
  --doc 'COPY_URL' --command block_move_after \
  --block-id 'DESTINATION_ANCHOR' --src-block-ids 'SOURCE_A,SOURCE_B'

# 插入新增组件。
lark-cli --profile codex docs +update --as user \
  --doc 'COPY_URL' --command block_insert_after \
  --block-id 'CURRENT_ANCHOR' --content @./fragment.xml
```

- 整节移动取标题与所属正文的完整序列，目标锚点在源序列之外。`block_move_after` 的底层参考声明支持所有块类型；实际容器约束以响应和回读为准。
- 多块替换用 `--start-block-id FIRST --end-block-id LAST`，仅限同一个直接父节点下、连续且正向的闭区间。列表项替换用 `<li>`；不能跨容器拼一个替换范围。简单行内改字才用 `str_replace`。
- 先局部验证，再串行执行。结构写入后重新 fetch，刷新块 ID、顺序、章节范围和版本。可通过 `--revision-id` 传入已观察版本；版本变化先重新对齐，不能将默认的最新版本当作并发保护。
- 同一块的多处修改合并为一次 patch。资源或未知/只读块优先保留并移动外围内容；避免重建其容器。单独复制块的支持面有限，bitable、同步块、OKR 等不支持 `block_copy_insert_after`。
- 必须回放已有引用时，从当前副本响应提取完整 `reference_map` 对象到文件，给 update 加 `--reference-map @./reference-map.json`。保留资源的原有 token、src、data-ref 等字段。

### 在某个块前面插入

DocxXML 只有「插到某块后面」。要插到目标块 T 前面（如给一级标题补分割线）：

```bash
# 1. 新块插到 T 后面
lark-cli --profile codex docs +update --as user --doc 'DOC' \
  --command block_insert_after --block-id 'T_ID' --content @./hr.xml     # hr.xml 内容为 <hr/>
# 2. 重新 fetch，找到新块 ID（X_ID）
# 3. 把 T 移到新块后面
lark-cli --profile codex docs +update --as user --doc 'DOC' \
  --command block_move_after --block-id 'X_ID' --src-block-ids 'T_ID'
```

前一块是同一父级下的顶层段落、标题等普通块时，也可以直接 `block_insert_after` 到这个前一块后面，一步完成、不挪作者的块；前一块是列表项、表格、callout 等容器或容器内部的块，或目标是正文第一块时，用上面的两步法。每步后重新 fetch 再取 ID，不复用旧 ID。批量补线逐个处理，最后用 `diff_handedits.py 改前 改后 --ignore-tag hr` 确认正文无其他变化。2026-12-16 在合成文档上实测成功。

每次写入检查退出码、信封 `ok`、`data.result`、warnings、tips 和实际更新数。`partial_success` 或响应未知时先回读定位实际结果，再只修复受影响部分；重试上限沿用主文件。完成条件是回读中的真实结构与预期一致，不能仅据 API 成功继续。

## 3. 新建与原地改写

### 新建（继承 lark-doc 的从零创作工作流）

新建按已安装 `lark-doc/references/lark-doc-create-workflow.md` 的 8 步走，本 skill 的写作与版式标准是叠加在上面的内容与版式约束，不另起一套流程：

| lark-doc 步骤 | 本 skill 要做的 |
| --- | --- |
| Step 1 读者任务与硬约束 | 主 SKILL.md「新建流程」第 1 步：读者、用途、系列、事实来源；同系列先 fetch 已有篇 |
| Step 2 选 genre contract | 培训课件、手册一般按 `route-knowledge`，方案按 `route-workplace`；读对应文件后确认 |
| Step 3 资料与表达机会 | 「新建流程」第 2 步：主线、一级章节、核心问题、画板清单；表达方式按 writing-standards 第 5–10 条 |
| Step 4 Presentation Decision＋init-draft | `presentation_mode` 一般为 `normal`；画板写进 `visual_plan.blocks`；实际执行 init-draft，记下 `cwd`、`workspace`、`draft_path` |
| Step 5 写 release candidate | 用 `example_build.py` 的写法组装，输出到 `<cwd>/<draft_path>`，SVG 放 `<workspace>/svg/`，画板路径写 `@./<workspace>/svg/NAME.svg` |
| Step 6 Draft Profile Check | 先 `docs +script --command parse`（看 `data.assessment.status`），再跑本 skill 的 `lint_docxml.py`、`check_svg.py` |
| Step 7 创建 | `docs +create` 用同一个 `draft_path`；有 warning 或局部失败不重建，按 update 流程最小修复 |
| Step 8 交付 | 主 SKILL.md「新建流程」第 6 步 |

```bash
SKILL_DIR=/本技能目录的绝对路径
cd /本次工作目录
# Step 4：JSON 字段按 Step 1–3 的结论填写，不照抄
lark-cli --profile codex docs +script --command init-draft --format json \
  --presentation-decision '{"audience":"…","reader_task":"…","genre_contract":"route-knowledge","adapter":null,"presentation_mode":"normal","visual_plan":{"reason":"…","blocks":[{"type":"whiteboard","min_count":1,"purpose":"…"}]}}'
# Step 5：组装脚本把 doc.xml 写到 <draft_path>，SVG 写到 <workspace>/svg/
# Step 6
lark-cli --profile codex docs +script --command parse --content @./WORKSPACE/draft.xml --format json
python3 "$SKILL_DIR"/scripts/lint_docxml.py ./WORKSPACE/draft.xml
python3 "$SKILL_DIR"/scripts/check_svg.py ./WORKSPACE/svg/*.svg --render ./WORKSPACE/png/
# Step 7：放到知识库节点下（wiki 节点 token）或文件夹下；个人空间用 --parent-position my_library
lark-cli --profile codex docs +create --as user \
  --parent-token 'WIKI_NODE_OR_FOLDER' --content @./WORKSPACE/draft.xml > ./create.json
```

从响应记下 `data.document.document_id`、`url` 和 `new_blocks` 里的画板 token；结果未知先按标题在目标位置查重再决定是否重建。随后按第 6 节回读核验，并保存两样东西供下次改写找手改：回读快照 `after-write.full.json`，以及每张画板的 raw 快照 `boards-after-write/<token>.json`（命令见下）。2026-12-16 实测 init-draft、parse（`status: passed`）与这里的组装稿衔接正常。

### 原地改写（只在用户明确要求直接改原文时）

用户说「更新一下那篇」「再改改」而没说改原文，不走这里，走精修副本或先问一句改哪里。本 skill 之前写的文档也不因此获得原地写入权限。

```bash
SKILL_DIR=/本技能目录的绝对路径
cd "/证据目录"   # 项目约定的证据目录；没有约定时用 ~/Library/Application Support/lark-doc-refine/evidence/<日期-主题>/

# 1. 备份并记两种版本号：revision_id 用于并发保护，history_version_id 用于回滚（2026-12-16 实测两者是不同的号）
lark-cli --profile codex docs +fetch --as user --doc 'DOC_URL' --detail full > ./backup.full.json
BACKUP_TIME=$(date -u +%Y-%m-%dT%H:%M:%SZ)
#   backup.full.json 的 data.document.revision_id 记为 REV；content 以 <fragment> 开头说明不是全文，重新 fetch
lark-cli --profile codex docs +history-list --as user --doc 'DOC_URL' --page-size 20 > ./history-1.json
#   has_more 为 true 时带 --page-token 继续存 history-2.json …；pick_history.py 退出码 3 就再翻一页
python3 "$SKILL_DIR"/scripts/pick_history.py ./history-*.json --revision REV --backup-time "$BACKUP_TIME"
#   退出码 0：最后一行是 HVID；1：同号多条分不清或找不到，不自行选，交用户决定，此时不做原地整篇重写
# 评论清单：默认只列未解决评论，必须 --solved-status all，逐页存到 has_more=false
lark-cli --profile codex drive +list-comments --as user --url 'DOC_URL' --solved-status all --page-size 100 > ./comments-1.json

# 2. 存当前每张画板的 raw 快照（token 从 backup.full.json 的 <whiteboard token=…> 取，逐张执行）
mkdir -p ./boards-now
lark-cli --profile codex whiteboard +query --as user --whiteboard-token 'TOKEN' --output_as raw > ./boards-now/TOKEN.json

# 3. 找手改：上次写入后的快照 vs 现在，带画板目录
python3 "$SKILL_DIR"/scripts/diff_handedits.py ./after-write.full.json ./backup.full.json \
  --boards-before ./boards-after-write --boards-after ./boards-now
#   退出码 1：「+」行是作者手改，全部并入新稿；退出码 3：有画板没比较（缺上次快照），结果未知；
#   没有上次快照时，通读全文，把与本 skill 标准不同的写法当作作者有意为之，先问或保留。
```

4. **整篇重写前过关卡**：手改并入新稿后，重新回读、重跑第 3 步直到退出码 0，再跑：

   ```bash
   SKILL_DIR=/本技能目录的绝对路径
   python3 "$SKILL_DIR"/scripts/overwrite_guard.py ./backup.full.json ./new.xml \
     --handedits-exit 0 --comments ./comments-1.json   # 多页就按顺序给多个 --comments
   ```

   `--handedits-exit` 填第 3 步 diff_handedits.py 的真实退出码，只有 0 放行（1 有手改、2 读取失败、3 画板没比较都拦）。关卡拦下（有任何解决状态的评论或锚点、图片/附件/视频/嵌入表等资源、画板没核过或没重画、新稿画板不是带源文件的 SVG）就不用 overwrite；输入不完整（content 是 fragment、评论清单缺页）返回 2，同样不放行，改用第 2 节的区间 `block_replace`、`block_move_after` 绕开这些块。用户同意删掉的画板用 `--drop-board TOKEN` 声明。overwrite 不传 `--reference-map`：评论等引用经 overwrite 回放能否保住没有验证，所以关卡直接拦下有引用的文档。
5. **写入**：

   ```bash
   lark-cli --profile codex docs +update --as user \
     --doc 'DOC_URL' --command overwrite --content @./new.xml --revision-id REV
   ```

   overwrite 清空并重建全文：2026-12-16 实测画板随新稿 SVG 重建、token 换新，文档 ID 与链接不变。
6. **核对**：回读后跑 `diff_handedits.py ./backup.full.json ./after.full.json`，确认差异只在计划改动的地方；只补分割线这类改动加 `--ignore-tag hr`，应为无差异。再按第 6 节抽检、量画板外框，并存新的 `after-write.full.json` 与画板快照。
7. **回滚**（核对不过或改坏时）：

   ```bash
   SKILL_DIR=/本技能目录的绝对路径
   lark-cli --profile codex docs +history-revert --as user --doc 'DOC_URL' --history-version-id 'HVID'
   #   返回 running 时用 docs +history-revert-status 查到 done 为止；其他终态停止并报告
   lark-cli --profile codex docs +fetch --as user --doc 'DOC_URL' --detail full > ./after-revert.full.json
   # 回滚后的每张画板也存 raw 快照（token 从 after-revert.full.json 取）
   mkdir -p ./boards-after-revert
   lark-cli --profile codex whiteboard +query --as user --whiteboard-token 'TOKEN' --output_as raw > ./boards-after-revert/TOKEN.json
   python3 "$SKILL_DIR"/scripts/diff_handedits.py ./backup.full.json ./after-revert.full.json \
     --boards-before ./boards-now --boards-after ./boards-after-revert
   ```

   退出码 0 才算回滚核对通过；1 照实报告差异（例如画板 token 没恢复），3 说明还有画板没存快照。2026-12-16 在测试文档上实测：追加一段后按 `history_version_id` 回滚，正文 83 块、画板 token 和画板内容都与改前一致。

## 4. 原生组件语法

具体属性查 `lark-doc/references/lark-doc-xml.md`。成体系长文的组件优先用 `scripts/docx_kit.py` 生成（标题、文首块、核心问题、各类高亮块、表格、代码块、画板都已按标准封装）；精修时也可直接写片段：

```xml
<blockquote><p><b>核心问题</b>：本章要回答的问题。</p></blockquote>
<p>正文，<b><span text-color="rgb(216,57,49)">关键结论</span></b>节制使用。</p>
<callout emoji="📖" background-color="rgb(240,244,255)" border-color="rgb(130,167,252)">
  <p><b>术语</b>：一句话定义。</p>
</callout>
<grid>
  <column width-ratio="0.5"><callout emoji="✅" background-color="rgb(240,251,239)" border-color="rgb(142,224,133)"><p>好的写法</p></callout></column>
  <column width-ratio="0.5"><callout emoji="⛔" background-color="rgb(254,241,241)" border-color="rgb(249,142,139)"><p>差的写法</p></callout></column>
</grid>
<table>
  <colgroup><col width="240"/><col width="580"/></colgroup>
  <thead><tr>
    <th background-color="light-gray" vertical-align="top"><p><b>事项</b></p></th>
    <th background-color="light-gray" vertical-align="top"><p><b>说明</b></p></th>
  </tr></thead>
  <tbody><tr>
    <td vertical-align="top"><p>某事项</p></td>
    <td vertical-align="top"><p>对应说明</p></td>
  </tr></tbody>
</table>
<hr/>
<pre lang="plaintext"><code>可复制的模板，不含尖括号与和号</code></pre>
```

- 合法嵌套为 `grid → column → callout`，列宽比例总和为 1。callout 子块仅支持 p、ol、ul、checkbox 与行内标签；图、表、画板、代码块和分栏放在 callout 外。
- 原生文档表格用 `<table>`，已有 Sheet 用 `<sheet>`，两者保持业务用途。table 支持列宽、背景、垂直对齐及 rowspan/colspan；合并覆盖的单元格不重复写。
- 高亮块只用 writing-standards 第 6 条的语义与配色；精修时既有样式先保留。片段不另加文档 `<title>`。正文 `& < >` 转义为实体，换行用 `<br/>`；代码块里不写这三个字符（飞书不解码实体，会原样显示）。
- 本地 `lark-cli --profile codex docs +script --command parse --content @./fragment.xml --as user` 可辅助解析；它不是服务端 schema validator，不能替代实际写入与页面验收。

## 5. 画板（一律 SVG）

画板一律用 SVG，不用 Mermaid；风格和自检要求见 writing-standards 第 10 条。精修时已有非空画板保留内容，只移动其文档块；补充图示用独立新板，确认新 token 不在源文画板清单里再写。

```bash
SKILL_DIR=/本技能目录的绝对路径
# 1. 画：参照 scripts/example_build.py 的 board()，用 svg_kit 生成 svg/NAME.svg，svg_kit.WARN 必须为空
# 2. 本地自检并用本机 Chrome 无头渲染 PNG，打开看
python3 "$SKILL_DIR"/scripts/check_svg.py svg/*.svg --render png/
```

写入有两种方式：

```xml
<!-- 随正文写入（docs +create / overwrite / block_insert_after），路径相对执行命令时的当前目录 -->
<whiteboard type="svg" path="@./svg/NAME.svg"></whiteboard>
```

```bash
# 改已有画板：整板替换原 token，文档里的画板块和位置不变
lark-cli --profile codex whiteboard +update --as user \
  --whiteboard-token 'BOARD_TOKEN' --input_format svg \
  --source @./svg/NAME.svg --overwrite --idempotent-token 'STABLE_KEY_AT_LEAST_10_CHARS'
```

写入后逐张核对（2026-12-16 实测可用）：

```bash
SKILL_DIR=/本技能目录的绝对路径
# 外框必须等于 viewBox，不等说明有元素越界，飞书会把内容压小
lark-cli --profile codex whiteboard +query --as user \
  --whiteboard-token 'BOARD_TOKEN' --output_as raw > ./board.raw.json
python3 "$SKILL_DIR"/scripts/board_bbox.py ./board.raw.json --svg ./svg/NAME.svg

# 看飞书实际渲染；导出图会补成方形白底，看内容不看留白
lark-cli --profile codex whiteboard +export --as user \
  --whiteboard-token 'BOARD_TOKEN' --output-type preview --output ./prev
```

- 新画板 token 从写入响应的 `data.document.new_blocks`（`block_type` 为 whiteboard 的 `block_token`）取，再以 full fetch 核对位置。
- `--overwrite` 会先清空整板，只对本次要重画的板用；精修副本里源文复制来的既有板不用。同一次逻辑写入的重试复用 idempotent-token，结果未知先回读。
- SVG 中多边形箭头头会被转成小图片节点，属正常；mask、clipPath、pattern 和阴影以外的 filter 会降级，`check_svg.py` 会提醒。
- 批量处理多张画板时，用「token 与名称成对」的映射文件，不用 zsh 数组下标（从 1 开始，易错位）。

完成条件：每张画板外框等于画布、预览可读、关系与正文一致，文档里对应块加载正常。

## 6. 最终回读与验证边界

新建与原地改写的回读核验（精修副本也适用；精修别人文档 lint 加 `--profile refine`，只美化加 `--profile format`）：

```bash
SKILL_DIR=/本技能目录的绝对路径
lark-cli --profile codex docs +fetch --as user --doc 'DOC_URL' --detail full > ./after-write.full.json
# 回读抽检：标题、文字块数、画板/表格/分割线数、链接与本地稿一致，关键段落都在，版式 0 错误
# 这不是全文保真证明；原地改写的全文差异用 diff_handedits.py
python3 "$SKILL_DIR"/scripts/lint_docxml.py ./after-write.full.json --compare ./doc.xml \
  --key '关键段落片段一' --key '关键段落片段二'
```

再按第 5 节逐张量画板外框、看预览。精修别人的文档时 lint 加 `--profile refine`。

保存副本修改后的完整快照供主文件保真检查使用。原生表格局部响应若为切片，用 fetch 的 `--scope range --start-block-id TABLE_ID --end-block-id TABLE_ID` 读取全表。核对资源内容、引用目标与实际位置；必要时再用 `drive +list-comments` 检查评论，comments sidecar 本身不证明锚点保留。

最后回读原稿核验未变，并打开副本检查真实页面。结构回读、本地解析或本地 PNG 都不能替代文档的真实视觉验收；页面不可访问时标记“视觉待验”。

2026-12-16 用 CLI 1.0.96 在常浩「我的空间」的合成测试文档上跑通：`docs +create`（含 SVG 画板）、回读 lint 对比、`whiteboard +query --output_as raw` 量外框（等于画布）、`+export --output-type preview`、「插到某块前面」两步法、`overwrite` 原地覆盖（ID 与链接不变、画板 token 换新），以及 callout emoji 支持范围（🧭 等被换成 💡，分部横幅改用 📍）、🚫 配色归一两处存储差异。

本参考在 2026-09-07 使用 CLI 1.0.89 跑通合成文档的读取、服务端复制、局部替换、原生块移动与 SVG 画板插入，回读了结果并查看副本关键区域；新增画板已导出预览检查。显式版本的 whiteboard-cli 0.2.13 版本/help 可运行，未证明其全局安装。这些证据覆盖本次测试路径，不能代替每次执行的权限、保真和真实页面验收。
