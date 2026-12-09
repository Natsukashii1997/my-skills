---
name: report-page
description: 「报告长页（已收口至 ui-styles）」：本技能的核心能力（动态场景结构、专业书面规范、数据结构图 × 场景仿真图双体系、暗色薄荷青 / 亮色钴蓝双主题长报告）已完整整合升级进 `ui-styles` v4.0.0（默认风格 `dual-narrative` + 自动化质检 `audit.mjs`）。仅在用户显式点名 `report-page` 或需复用旧版构建脚本 `scripts/build.mjs` / `lint.mjs` 时进入，并立即转交 `ui-styles` 执行。
metadata:
  version: "1.2.0"
  governance:
    network: optional
    external-writes: optional
    destructive-actions: none
    credentials: none
    dependencies:
      - ui-styles
---

# 报告长页（薄路由 → `ui-styles`）

> **统一入口声明**：`report-page` 已于 2026-12-09 完整收口合并至 **`ui-styles`（v4.0.0）**，消除两个技能之间的路由冲突。

## 执行指令

收到任何「做成报告页 / 报告长页 / 调研分析 / 方案设计 / 数据看板规划 / 经营复盘 / 按老师那种报告做」请求时：

1. **立即转读并严格执行 `ui-styles`**（位于 `../ui-styles/SKILL.md`），默认选用 **`dual-narrative`（双主题叙事：暗色深黑薄荷青 × 暖琥珀 / 亮色雪白钴蓝 × 深暖铜）**；
2. 同步按需加载 `ui-styles` 中的两份进阶参考：
   - `../ui-styles/references/editorial-and-viz.md`（原 `report-page` 的 4 类场景动态结构推导、正式书面规范与可视化双体系）
   - `../ui-styles/references/craft-patterns.md`（7 大高说服力交互原语蓝图与代码级防破版处方）
3. 交付前统一运行 `ui-styles` 的全自动质检门禁：
   ```bash
   node ../ui-styles/scripts/audit.mjs page.html <截图目录> --strict
   ```

## 遗留兼容说明

本目录下的 `assets/` 与 `scripts/build.mjs`、`scripts/lint.mjs` 仅为既有回归测试（`tests/report-page.test.mjs`）与历史源文件兼容保留，新建报告一律直接走 `ui-styles` 单文件 HTML 管线，不再基于旧骨架新建页面。
