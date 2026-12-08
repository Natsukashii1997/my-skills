# 组件目录

组件分两类：**文字组件**直接写 HTML（类名照抄）；**图形组件**只写数据，由 `assets/kit.js` 画出来。所有组件只引用 `kit.css` 里的令牌。完整用法看 [../assets/example.src.html](../assets/example.src.html)。

## 骨架和文字组件（写 HTML）

| 组件 | 写法 | 注意 |
|---|---|---|
| 顶栏导航 | `header.top > .in > .brand + nav.nav > a[href=#id]` | 标签 4 个字；点击平滑滚动，当前节自动高亮 |
| 首屏 | `header.hero > .wrap > h1(em) + p.lede + .evid(figure[data-viz] + ul.figs) + dl.meta` | `.figs` 每行 `<li><b>数字</b><span>说明</span></li>`；`.meta` 里必须有“口径” |
| 章节 | `section.sec[#id]`（隔一节加 `.alt`）`> .wrap > .sh > h2[data-n]` + `.bd` | 不加 kicker、eyebrow |
| 读法 | `p.lead`，原话用 `<q>「…」</q>`，重点用 `<b>` | 先证据后判断 |
| 结论清单 | `ol.concl > li > span.tg + p.cl + p.ev` | 一页结论专用 |
| 数据事实 | `.facts > div > .v + b + p` | 一组带大数字的发现，最多 3 个 |
| 材料台账 | `.ledger > div > b + p + span.bdg.t-acc / t-acc2 / t-mute / t-risk` | 可直接用 / 要拍板 / 只看方向 / 待补 |
| 表格 | `.frame.tw > table.tbl.stack`，每个 `td` 写 `data-l` | 窄屏自动变成“标签：内容” |
| 提示块 | `.call > h3 + 正文` | 一块只讲一件事；标题级别不跳级 |
| 公式 / 规则 | `pre.code`，`.kw` 关键词，`.cm` 注释 | |
| 分组清单 | `.tm > .tg2 > .th(span.pp.p0 / p1 / p2 + b + small) + ul.tl > li(span.c + b + code + small)` | 优先级 P0 红、P1 琥珀、P2 描边 |
| 待确认清单 | `ol.chk > li > span.bx + div(b + p) + span.pp` | 写清不补会怎样 |
| 旁注 | `.pair > 主体 + aside.note(b + 文字)` | 宽屏放进右侧 232px 旁注栏 |
| 收尾条 | `footer.nextbar > .wrap > span.lb + p + small` | 只写下一步的一件事 |

## 图形组件（写数据）

写法统一：

```html
<figure class="fig" data-viz="组件名">
  <script type="application/json">{ …数据… }</script>
  <figcaption class="cap"><b>图 N</b>这张图证明了什么。</figcaption>
</figure>
```

加 `data-frame="none"` 不要外框。`tone` 只能是 `acc`（主线 / 系统）、`acc2`（人 / 对照 / 要拍板）、`risk`（风险）、`cat`（分类）、`mute`（中性）。带 ★ 的是必填字段，检查脚本会查。

### units 份额格
`★total` 总量；`per` 每格多少（或 `cells` 直接给格数）；`cols` 每行几格；`title`、`unitNote`、`aria`；`★parts[]`：`share`（0–1）、`tone`、`hollow`（画成空心点，适合“没发生 / 缺失”的那部分）、`big`（大字，如“60%”）、`label`、`sub`。最后一组自动补满剩余格。颜色自动压低到 55–78%，不要用整块实色。

### dayline 一天场景
`★hours` 24 个数；`peaks` 尖峰小时；`night` 如 `[23,7]`；`unit`、`counter`（“已来信”）、`title`、`feedTitle`、`seconds`（指针走完 24 小时的秒数，默认 18，不含停顿）、`hold`（每个推送时刻停顿的毫秒数，默认 1200；四个时刻时一共约 23 秒）；`★moments[]`：`t`（“08:30”）、`title`、`sub`、`lines[]`、`fact`。默认显示终态，进入视口自动播一次；能暂停、重播、拖动。

### graph 对象关系图
`cols`、`rows`（网格，默认 3×3）、`w`、`h`、`nodeW`、`coreW`、`hint`、`aria`；`★nodes[]`：`id`、`title`、`fields[]`、`warn`（红字一行）、`note`（点开时显示）、`kind`（`core` 中心 / `time` 带期限 / `raw` 原始记录 / 默认业务对象）、`col`、`row`；`★edges[]`：`from`、`to`、`label`（写基数和含义，如“1:N 订单”）；`legend[]`：`kind`、`label`。连线自动走直角，同一侧多条线自动错开；悬停或键盘聚焦一个对象只亮它的关系，点一下固定。

### states 状态机
`title`；`★main[]`：`[状态名, 冒出的待办编号]`；`branch`：`lead`（如“任一阶段长期没消息”）、`items[]`。

### flow 链路逐步演示
`intro`、`loop`（回写说明）、`interval`（毫秒）、`colWidths`；`★columns[]`：`title` + `nodes[]`（`id`、`label`、`sub`、`code: true` 用等宽显示事件名）或 `card`（`id`、`pp`、`head`、`who`、`quote`、`notes[]`）；`★steps[]`：`title`、`text`、`on[]`（这一步点亮的节点 id，可含 `loop`）、`actor: "human"`（人做的步骤用琥珀）。手动播放，默认终态。

### compare 两组倍数对比
`★a`、`★b`：`name`、`n`（样本说明）、`tone`；`max`（最大倍数，默认 8）、`legendNote`；`★metrics[]`：`name`、`unit`、`note`（如“越低越快”）、`a`（单值）、`b`（单值或 `[低, 高]` 区间）、`suffix`（如“%”）、`dp`（区间的小数位）、`evenText`（落在区间内时的说法）。按倍数排序，条长按对数画，落在对方区间内的标“差不多”。

### roadmap 分期泳道
`unit`、`phaseLabel`、`gateLabel`、`legend`；`★phases[]`：`id`、`name`、`span`（“两周半”）、`weeks`（决定列宽）、`open`（没有终点）、`gate`（验收线）；`★lanes[]`（工作类别名）；`★items[]`：`phase`、`lane`、`label`、`pre`（开工前要先补的，虚线框）。

### scorecard 能力评分表
`cols`（改列名）；`★rows[]`：`name`、`objects`、`phase`、`cost`（1–3）、`costNote`、`verify`（`yes` / `part` / `no`）、`verifyNote`、`risk`。自动出按期筛选按钮。

### bars 横条
`title`、`unitNote`、`unit`、`max`；`★items[]`：`label`、`sub`、`value`、`tag`（对应到哪里，前面自动加箭头）、`tone`。

### 模拟视图画板（mock-*）
共用：`★board`：`title`、`note`（必须含“示意”）、`h`（实际高度，默认 900）；`app`：`name`、`tabs[]`、`active`、`date`、`search`、`user`。按 1440 宽画，页面上整体缩放，可切到原尺寸。

- **mock-workbench 三栏工作台**：`★list`：`title`、`hint`、`count`、`more`、`tiers[]`（`name`、`tone`、`hint`、`rows[]`：`name`、`tag`、`why`、`when`、`on`）；`★detail`：`name`、`tag`、`chips[]`（`text`、`hi`）、`line`、`action`、`stats[]`（`k`、`v`、`s`、`warn`）、`messages[]`（`who`、`time`、`text`、`me`、`promise`）、`needsTitle`、`needs[]`、`risks[]`（`text`、`level`、`hi`）；`★side`：`stage`（`steps[]`、`current`）、`actionsHint`、`actions[]`（`icon`：chat / user / cal / grid / edit / tag，`label`、`writes`、`on`）、`memoTitle`、`memo`、`memoBy`。
- **mock-calendar 月历**：`★year`、`★month`、`today`（“YYYY-MM-DD”）、`weekStart`（1 周一起）、`title`；`★legend[]`：`type`、`label`、`tone`；`past`：`{日期: "来信 71 · 试听 4"}`；`★events`：`{日期: [[type, 文字], …]}`；`keyNodes[]`：`date`、`type`、`label`、`sub`；`totals[]`：`v`、`label`；`upcoming`：`title`、`note`、`from`、`days`、`items[]`（`date`、`type`、`label`）。日期和星期由脚本算，不会错位。
- **mock-chat 会话 + 右侧边栏**：`rail[]`（图标名）；`★chats[]`：`name`、`time`、`last`、`unread`、`on`；`★thread`：`title`、`members`、`why`（高亮框角标）、`input`、`items[]`（`{day}` 日期分隔，或 `who`、`time`、`text`、`me`、`tag`；`hl: true` 的连续几条框在一起）；`★side`：`name`、`tag`、`line`、`stage`、`alert`（`title`、`text`、`actions[]`）、`summary`（`title`、`items[]`）、`actions`（`title`、`items[]`：`label`、`hint`、`on`）、`foot`。

## 加一个新组件

1. 在 `kit.js` 加 `RK['名字'] = (host, spec, figure) => { need(spec, [...]); host.innerHTML = …; }`：只吃数据，所有文字过 `esc()`，颜色用 `tone()`，默认显示终态，交互要有键盘路径。
2. 样式写进 `kit.css`，只引用令牌，类名加组件前缀防撞名（之前 `.ev`、`.tg`、`.cm`、`.lv` 都撞过）。
3. 在 `scripts/lint.mjs` 的 `NEED` 登记必填字段，在本文件写字段说明。
4. 在样例里用一次，跑 build → lint → 截图 1440 / 400 → ui-preflight。
