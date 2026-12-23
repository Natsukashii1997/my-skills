# 4B 按论证选择组件

在本包目录执行。先写本题的 UTF-8 正文片段（不含 html、head、body），使用下列约定。无需读取整份母版。

```html
<header class="hero"><div class="wrap"><h1>核心<em>判断</em></h1><p class="lede">范围和依据</p></div></header>
<main><section class="sec" id="choice" data-nav="取舍"><div class="wrap">
<div class="sec-head"><h2>章节判断</h2><p class="lead">限定条件</p></div>
<div class="bd"><div class="g2"><div class="card"><h4>选项</h4><p>影响与条件</p></div></div></div>
</div></section></main>
```

```sh
node scripts/compose.mjs 正文片段.html 新报告.html "简短报告名"
node scripts/audit.mjs 新报告.html ./audit-shots --widths 1440,400 --dual --strict
```

自动提取共用样式、光幕、导航、亮暗切换，挂载选用的交互，生成离线单文件。section.sec 用不同英文 id 和简短 data-nav，可交替加 alt。仅需指定组件结构时执行 `node scripts/compose.mjs --show 组件名`，输出单个示例。重建本题内容、数据、属性和图注，不能保留模拟业务。片段只包含自写的可信代码，用户原文先转义。无 Node 时按相同结构手动内联壳及所需脚本，标注未完成项。

|阅读任务|可选组件名或类|取舍|
|---|---|---|
|首屏|.hero-figs / .dm-card / .src-strip|主张配关键数字、构成、对照或案例。点阵标近似，不能伪造比例|
|组别差异、增量|bars / lollipop|可比口径、起点一致，增量写权重|
|构成、拆解|segments / .mt-wrap|互斥分类才堆叠，精确值另列|
|趋势|hourly|真实时间序列，缺期不补零，保留读数|
|同单位配对|dumbbell|对应关系明确，口径不同改用文字矩阵|
|二维关系|scatter|有原始点才绘，注明分割依据、样本及潜在混杂|
|交叉核验|validation|微图解释不同证据的贡献、相关性及分歧，不凑三组|
|多角色事件|wecom|时序与切换确有意义才回放，至多一处，脱敏、可重播|
|目标机制|decision|标方案示意，事件、规则、操作反馈一致，模拟不真实回写|
|取舍与实施|.tw>.tbl / .ledger / roadmap|可用比较矩阵、责任卡或阶段门槛，已决定推进才排期|

定性研究可用反例对读、时间线、证词矩阵和决策边界。有多种关系却只画柱形时重选；删图不影响理解则删。图框用 figure.fig 内 .vis、.vis-head 及 figcaption.cap。优先用同一底表生成正文、图形和提示。关键比率写 `<b data-rate="7/8">87.5%</b>`，跨处复用加同一 data-metric 值。百分点差可写 `<span data-pp="6.8,11.8">+5.0</span> 个百分点`，降幅用负号。自定义阈值和文案仍逐项回查。不得把原始记录嵌入页面。

### 换数据
保留骨架和必需 id，改完可见文字也要改 aria-label、data-labels、data-meta、data-result 和默认读数。wecom、hourly、decision 各限一个。以下是可选绘图约定，其他口径可自绘。
- .dm-grid 的 data-counts 为三类计数数组。下列 SVG 的 data-rows 是 JSON 行数组，组别须互斥、分母为正。核对 figure 的 data-totals，用逗号分隔独立核算的总数。
- bars 每行 [组名,原分子,原分母,新分子,新分母]，合计填后四列各自之和，data-emphasis 指突出前几组。hourly 每行 [甲分子,甲分母,乙分子,乙分母]，data-cut 为前期长度，合计按前后期各填两组合并的分子、分母。
- scatter 每行 [总量,横轴计数,纵轴计数,结果计数]，data-cut 填 [横向分界率,纵向分界率]，取值0到1，合计按总量、横轴、结果填写。data-labels 最后一项为点的单位。

## 4C 交付检查
- 总编复读全部可见文字、图例、按钮、回放、悬停、折叠、附录。复算主张，检验因果、反证和隐私，发现研究问题退回数据阶段。
- 薄荷青暗色、钴蓝亮色、暖色对照沿用母版。等高对照、数字等宽、左数右文居中；防孤字、图例重叠、裁切。SVG 用 --svg-ink、--svg-sub、--svg-acc、--svg-acc2、--svg-grid 等变量或 currentColor，小图标用线性 SVG 锁尺寸，禁装饰表情。400px 只允许局部图表滚动或改排，保留可读数值，打印用亮底。
- 必跑上方完整命令。逐张查看各宽度双主题截图，实际操作导航、切换、所用交互及打印。逐条处置 review，复核未绑定数字和复杂背景。pass 仅代表执行到的机器检查。失败先修再验，环境不足只能交明确标记的未验稿，不能报正式通过。分别给研究、图文、页面结果与未验项。
