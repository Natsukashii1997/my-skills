# report-page 5.0.0

把本目录完整交给支持本地 Skill 的 Agent，保留文件相对位置。同名旧版先单独备份，避免两个版本同时生效。也可直接指定「读取本目录 SKILL.md，按其中流程处理下述材料」。无需其他 Skill、账号、网络、包管理器或额外模型。请勿把真实台账、录音和截图放进分发包。

## 从任务开始

|手头条件|可以直接这样提问|
|---|---|
|尚未收集材料|续费下降是否要换服务模式？先帮我定义问题和取数范围。|
|仅访谈|能访一名交付主管30分钟，可以翻工单。帮我拟一份核实返工成本的问题清单。|
|仅数据或语料|用所附两期记录判断渠道变化对签约率的影响，给经营简报，列出尚不能判断的部分。|
|双轨，先后不限|对照访谈和工单。新录音与原判断矛盾时回查订单，给出试点条件并制成 HTML。|
|已有定稿|只将批准的方案做成双主题页面。保留责任人和期限，不补绩效数字。|

可停在任一指定成果。研究时按需读手册，依据充分才做判断。成品可直接在浏览器离线打开，暗亮可切换。assets/reference.html 是全套交互的模拟研究样例，禁止把示例结论作为新项目依据。主流程只取设计和选定的组件。

## 本地工具

在包根目录运行。组装用已有 Node.js 18+，自动检查和截图还需 chrome-headless-shell（npx playwright install chromium-headless-shell）或 Chromium，macOS 上不自动用正式版 Chrome。自动查 Playwright 缓存、常见路径和 PATH，特殊位置用 CHROME_BIN 指向可执行文件。仅处理可信、自写的本地报告。无工具时研究可独立完成，HTML 未验部分须注明。

```sh
node scripts/compose.mjs --show scatter
node scripts/compose.mjs 正文片段.html 新报告.html "报告标题"
node scripts/audit.mjs 新报告.html 新截图目录 --widths 1440,400 --dual --strict
node scripts/shot.mjs 新报告.html 另一截图目录 --widths 1280 --hash light --motion
node scripts/test.mjs
```

[片段与数据格式](references/stage4-dual-narrative-ui.md) · [研究验收题](evals.md)。组装只新建文件。截图目录同名 PNG 会重写，长图按 8000 像素切片。audit 可读标准输入（文件名用 -），省略目录或加 --no-shots 不截图。shot 省略目录写入当前目录。两者使用独立临时浏览器，结束后清理本次工作目录。技术检查退出码 0 通过、1 有问题、2 参数不合法、3 执行失败。

严格检查覆盖 HTML 结构、脚本、文案风险、SVG、双主题控件、实际视口、对比度估算、图表计数、显式绑定数字和运行错误。主题约定为根元素 data-theme 及 data-set-theme 按钮。自定义交互需另验。必须复核 review、图片和未绑定数字，脚本无法证明业务事实、因果关系、完全匿名或所有显示状态。test 仅供维护回归，日常出报告无需运行。
