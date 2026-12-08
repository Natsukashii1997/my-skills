# 组件目录

组件分两类：**文字组件**直接写 HTML（类名照抄）；**图形组件**（数据图、结构图）只写数据，由 `assets/kit.js` 画出来。场景图不是组件，每份报告现画，组件库只给两样通用底座（文末）。所有组件只引用 `kit.css` 里的令牌。每种组件回答什么问题、数据怎么写，看参考页 [../assets/gallery.src.html](../assets/gallery.src.html)；起点是空骨架 [../assets/starter.src.html](../assets/starter.src.html)。

## 骨架和文字组件（写 HTML）

| 组件 | 写法 | 注意 |
|---|---|---|
| 顶栏导航 | `header.top > .in > .brand + nav.nav > a[href=#id]` | 标签 4 个字；点击平滑滚动，当前节自动高亮 |
| 首屏 | `header.hero > .wrap > h1(mark) + p.lede + .evid(figure[data-viz] + ul.figs) + dl.meta` | h1 建议 24 字内、`<mark>` 高亮一处；`.figs` 每行 `<li><b>数字</b><span>说明</span></li>`；`.meta` 里必须有“口径” |
| 章节 | `section.sec[#id]`（隔一节加 `.alt`）`> .wrap > .sh > h2[data-n](mark)` + `.bd` | h2 一个观点、建议 20 字内、`<mark>` 高亮一处；不加 kicker、eyebrow |
| 高亮 | 标题里 `<mark>关键词</mark>`；`<mark class="c">` 只变色 | 默认荧光笔下划线；每个 h1 / h2 恰好一处，同一页用同一种 |
| 读法 | `p.lead`，原话用 `<q>「…」</q>`，重点用 `<b>` | 先证据后判断，一两句，不重复标题 |
| 图前观点 | `h3.pt`，紧挨在它说的那张图前面 | 这张图证明了什么，一句话、建议 24 字内；一节两张以上数据图时每张都要有 |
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

### graph 对象关系图
`cols`、`rows`（网格，默认 3×3）、`w`、`h`、`nodeW`、`coreW`、`hint`、`aria`；`★nodes[]`：`id`、`title`、`fields[]`、`warn`（红字一行）、`note`（点开时显示）、`kind`（`core` 中心 / `time` 带期限 / `raw` 原始记录 / 默认业务对象）、`col`、`row`；`★edges[]`：`from`、`to`、`label`（写基数和含义，如“1:N 订单”）；`legend[]`：`kind`、`label`。连线自动走直角，同一侧多条线自动错开；悬停或键盘聚焦一个对象只亮它的关系，点一下固定。

### states 状态机
`title`；`★main[]`：`[状态名, 冒出的待办编号]`；`branch`：`lead`（如“任一阶段长期没消息”）、`items[]`。

### flow 链路逐步演示
`intro`、`loop`（回写说明）、`interval`（毫秒）、`colWidths`；`★columns[]`：`title` + `nodes[]`（`id`、`label`、`sub`、`code: true` 用等宽显示事件名）或 `card`（`id`、`pp`、`head`、`who`、`quote`、`notes[]`）；`★steps[]`：`title`、`text`、`on[]`（这一步点亮的节点 id，可含 `loop`）、`actor: "human"`（人做的步骤用琥珀）。手动播放，默认终态。

### compare 两组倍数对比
`★a`、`★b`：`name`、`n`（样本说明）、`tone`；`max`（最大倍数，默认 8）、`legendNote`；`★metrics[]`：`name`、`unit`、`note`（如“越低越快”）、`a`（单值）、`b`（单值或 `[低, 高]` 区间）、`suffix`（如“%”）、`dp`（区间的小数位）、`evenText`（落在区间内时的说法）、`focus: true`（图前观点只说这一行时标上，其余行压成中性色）。按倍数排序，条长按对数画，落在对方区间内的标“差不多”。

### roadmap 分期泳道
`unit`、`phaseLabel`、`gateLabel`、`legend`；`★phases[]`：`id`、`name`、`span`（“两周半”）、`weeks`（决定列宽）、`open`（没有终点）、`gate`（验收线）；`★lanes[]`（工作类别名）；`★items[]`：`phase`、`lane`、`label`、`pre`（开工前要先补的，虚线框）。

### scorecard 能力评分表
`cols`（改列名）；`★rows[]`：`name`、`objects`、`phase`、`cost`（1–3）、`costNote`、`verify`（`yes` / `part` / `no`）、`verifyNote`、`risk`。自动出按期筛选按钮。

### bars 横条
`title`、`unitNote`、`unit`、`dp`（小数位，写了就按它显示，如 41 显示成 41.0）、`max`；`★items[]`：`label`、`sub`、`value`、`tag`（对应到哪里，前面自动加箭头）、`tone`。

### line 折线 / 面积 / 柱
`★x` 横轴的格（如 0–23 时）；`★series[]`：`name`、`values`（和 x 一样长）、`tone`、`type`（`line` 默认 / `area` 面积 / `col` 柱）、`dash`（虚线，同一种颜色要分两组时用）；`unit`、`dp`（小数位）、`max`、`step`（纵轴刻度，不写自动取整）、`xUnit`（悬停读数里接在 x 后面，如“ 时”）、`xEvery`（每几格标一个横轴字）、`title`、`unitNote`、`aria`、`hint`；`marks[]`：`s`（第几组）、`i`（第几格）、`text`、`side`（`l` / `r` 标签往左 / 右偏，挨着边或彼此挤时用）；`bands[]`：`from`、`to`（格的序号，左闭右开）、`label`，画成浅色底的时段。悬停或聚焦后按左右方向键，图下读出这一格每组的值。

### donut 环形
`★groups[]`：每组一个环，几组并排比构成；`name`、`sub`、`center`（圈里的大字，不写就是总数）、`centerLabel`（圈里的小字）、`parts[]`：`label`、`value`、`tone`（默认 `cat`）。最多 5 份；同一种颜色的份按顺序由深到浅，颜色压在 20–78%，不用整块实色。百分比由 value 算，写在图例里；悬停或 Tab 到图例某一份，只亮这一份。`title`、`unitNote`、`unit`、`dp`。

### heatmap 热力图
`★rows[]`、`★cols[]`（字符串，或 `{name, sub}`）、`★values`（行 × 列的二维数组）；`tone`（默认 `acc`）、`unit`、`dp`、`max`、`rowTitle`（读屏用的行标题）、`title`、`unitNote`；`diff`：`label`、`sub`、`plus[]`、`minus[]`（列序号），加一列“plus 几列的均值 − minus 几列的均值”，正数用 `plusTone`（默认 `acc2`）、负数用 `minusTone`（默认 `acc`）。格子颜色深浅按值线性映射，最深 42%，格里的字始终是正文色，对比度够；行按想讲的顺序自己排（样例按差值从大到小）。用真表格（`<table>`）出，读屏能逐格读。

### radar 雷达图
`★series[]`：`name`、`tone`、`dash`；`★axes[]`：`label`、`values`（每组一个原始值）、`unit`、`dp`、`note`（这个轴怎么算，写在右表里）；`norm`（默认按“各组里的最大值 = 外圈”逐轴归一；`"none"` 表示值已是 0–100，配 `max`）；`axisTitle`、`title`、`unitNote`、`aria`。右边自动出原始值表，每轴最大的加粗；悬停某一组只亮它。至少 3 个轴。**检查脚本会查图注里有没有写“归一”。**

## 通用底座（给现画的场景图用）

场景图没有组件：画什么、长什么样，每份报告按任务自己画这个人眼前真实的界面或场合（默认内嵌 SVG，必须看先后才懂的才做压缩演示）。组件库只给两样不管画什么都用得上的底座，用不用由报告自己定。

### 场景图的标注

场景图的 figure 加 `data-kind="scene"` 和 `data-surface="画的是哪块真实界面或场合"`（如“班主任的企微电脑端会话窗口”；装进画板的算写了），图注或画板说明里写明哪些是“示意”（真实截图写“截图”），这两样检查脚本都会查；一节放两张以上场景图会提示。泳道、时间轴不是场景图。颜色只用令牌（SVG 里写 `fill="var(--acc)"`、`stroke="var(--line3)"`），图标用 `RK.icon(名字)`（`chat`、`user`、`cal`、`grid`、`search`、`bell`、`edit`、`tag`、`next`、`play`、`pause`、`redo`、`diamond`、`arr`）。

### 画板 `figure[data-board]`

现画的产品界面按电脑版 1440 宽写，装进画板，页面上整体等比缩放，带“按 100% 看”。

```html
<figure class="fig" data-kind="scene" data-board="1440 宽 · 数据为示意" data-title="界面名">
  <div>…按 1440 宽写的界面（HTML / SVG）…</div>
  <figcaption class="cap"><b>图 N</b>这张图说明了什么。</figcaption>
</figure>
```

`data-board`（★，要写“示意”或“截图”）、`data-title`、`data-w`（默认 1440）、`data-h`（不写按内容实际高度）。画板里只写电脑版，不写窄屏样式。

### 时间轴播放器 `RK.timeline(容器, 选项)`

交互场景自己按时间画，播放器只管时间：播放、暂停、重播、拖动、跳到关键时刻，开了「减少动态效果」只逐个跳到每个关键时刻。控件插在容器的图注前面。报告自己的脚本写在 `RK.ready(() => { … })` 里，放在 `kit.js` 引用之后。

```html
<script>
RK.ready(() => {
  const fig = document.querySelector('#这张场景图');
  const draw = (t, {playing}) => { /* 按 t 画出这一刻：改 SVG / HTML 的状态；playing 为真时才加过渡 */ return '这一刻的旁白'; };
  RK.timeline(fig, {render: draw, start: 0, end: 1440, marks: [{t: 510, until: 517, label: '关键时刻'}], density: [/* 可选：每段的量 */]});
});
</script>
```

- `★render(t, {playing})`：画出 t 时刻的画面，返回这一刻的旁白（可不返回）。同一个 t 必须画出同一个画面，拖动、跳转、播放才对得上。
- `start`、`end`（默认 0–1440，单位自定）、`format(t)`（时间怎么显示，默认 HH:MM）、`ticks[]`（`t`、`label`，横轴刻度）、`step`。
- `marks[]`：`t`（关键时刻）、`until`（这件事做完的时刻；播放时从 t 到 until 固定占约 1 秒，跳转和减少动态效果停在这里）、`label`（跳转按钮上的字，并排的几个字数一样）。
- `density[]`：可选，时间轴底纹（每段的量）。
- `seconds`（整段演示的秒数，默认 12，上限 20）：演示是压缩的，和场景里真实过了多久无关；关键时刻各占约 1 秒，其余时间按长短分给空档。`hold`（减少动态效果时每处停多少毫秒，默认 1600）、`playLabel`。
- `autoplay`：进入视口自动播一次。一页最多一个。
- 默认停在终点（完整终态）。脚本没跑时也要能看懂：把终态直接画在 HTML 里，`render` 只是改它。
- 返回 `{seek(t), play(), stop()}`。

## 加一个新组件

先确认值得加：同一种数据图或结构图在不同报告里反复要用，才收进组件库；只用一次的按数据直接画。场景画面不收进组件库。

1. 在 `kit.js` 加 `RK['名字'] = (host, spec, figure) => { need(spec, [...]); host.innerHTML = …; }`：只吃数据，所有文字过 `esc()`，颜色用 `tone()`，默认显示终态，交互要有键盘路径。
2. 样式写进 `kit.css`，只引用令牌，类名加组件前缀防撞名（之前 `.ev`、`.tg`、`.cm`、`.lv` 都撞过）。
3. 在 `scripts/lint.mjs` 的 `NEED` 登记必填字段，在本文件写字段说明。
4. 在参考页 `gallery.src.html` 里加一块（写它回答什么问题，数据标“示例数据”），跑 build → lint → 截图 1440 / 400 → ui-preflight；在 `tests/report-page.test.mjs` 补测试。能播放的另用 Playwright 按时间截帧，查播放、暂停、拖动和减少动态效果。
