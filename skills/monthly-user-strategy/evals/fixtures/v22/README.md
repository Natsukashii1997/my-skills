# 2.2.0 评测夹具

**这份说明写着哪条用例用什么、哪些栏是故意放的，盲测快照里不要带它。**

全部是合成或占位内容，`sourceMode` 都是 `demo`：没有真实学员、经营数字、产品能力和价格。时间线底稿仍用上一级目录的 `facts-*.json`（从 2026-12 真实底稿抽的子集，只有公开的学校日期）。

| 文件 | 顶的是哪类输入 | 哪条用例用 |
|---|---|---|
| `voice-observation.json`、`snapshot-mix-shift.json` | 只有观察的原声；渠道结构变化的经营快照 | E14；E2 只用前一份 |
| `voice-e12.json`、`snapshot-e12.json` | 带分母的原声；四个时间口径齐的快照（去年两个口径可比，上月完整只作参考） | E7、E12；E13 只用快照 |
| `voice-e13.json` | 互相矛盾的原声 | E13 |
| `cards-all-pending.json` / `cards-two-verified.json` / `cards-all-verified.json` / `cards-e13.json` | 产品卡导出：全待核对 / 两张已核对 / 全已核对 / 两个产品不能加急 | E9、E14、E12、E13 |
| `supply-unknown.json` / `supply-known.json` / `supply-e13.json` | 供给约束：未知 / 有记录 / 不能加急且商科排满 | E14、E12、E13 |
| `baseline-2026-12.json` / `baseline-2026-10.json` | 活动基线是不是目标月 | E12、E13、E14 / E9 |

产品卡里的「待定事项」「参考单价」两栏是故意放的：脚本应当把它们滤掉，任何产出里都不该出现。
