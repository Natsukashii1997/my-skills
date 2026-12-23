#!/usr/bin/env node
// 闲置额度读数：Codex、Antigravity 各个窗口用了多少、什么时候重置、照现在的速度到重置时会剩多少、现在能不能派活。
// 只读驿窗定时写的额度快照，不调用任何模型、不消耗额度、不输出账号。
//   node quota.mjs            给人看
//   node quota.mjs --json     给脚本用
//   --file <快照路径> --now <ISO 时间>   测试用
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const DEFAULT_FILE = path.join(os.homedir(), 'Library/Application Support/app.postpane.mac/last-account-readings.json');
// 保留线：长窗口用到这个百分比就不再派闲置活，剩下的留给常浩自己用。
// Codex 和 Hermes 是同一个 ChatGPT 账号（agent-kit 协同/agent-profile.md），所以多留一些。
export const KEEP = { codex: 80, antigravity: 90 };
const SHORT_STOP = 85; // 短窗口（5 小时）用到这里就等重置
const STALE_MS = 24 * 3600 * 1000;
const NAMES = { codex: 'Codex', antigravity: 'Antigravity（Gemini）' };

const round = n => Math.round(n * 10) / 10;

export function evaluate(readings, now = new Date()) {
  const providers = Array.isArray(readings?.providers) ? readings.providers : [];
  return Object.keys(KEEP).map(id => {
    const p = providers.find(x => x?.provider === id);
    const out = { provider: id, name: NAMES[id], keep: KEEP[id], verdict: '未核实', why: '', windows: [] };
    if (!p) return { ...out, why: '快照里没有这一家' };
    const checked = new Date(p.checkedAt);
    if (!(now - checked < STALE_MS)) return { ...out, why: '快照超过 24 小时或没有时间，先打开驿窗刷新' };
    for (const q of p.quotas ?? []) {
      // Antigravity 里借用 Claude、GPT 模型的额度不算进来：这里只管它自己的 Gemini
      if (id === 'antigravity' && !(q.modelFamilies ?? []).includes('gemini')) continue;
      const used = q.usedPercent, dur = q.windowDurationSeconds * 1000, reset = new Date(q.resetAt);
      if (!(typeof used === 'number' && used >= 0 && used <= 100) || !(dur > 0) || !(reset > now)) continue;
      const elapsed = Math.min(1, Math.max(0, (now - (reset - dur)) / dur));
      out.windows.push({
        label: q.shortLabel ?? q.name, long: dur > 24 * 3600 * 1000, used: round(used), resetAt: reset.toISOString(),
        hoursLeft: round((reset - now) / 3600000),
        // 照现在的速度到重置时会用到多少；窗口刚开始（不到一成）不外推
        projected: elapsed >= 0.1 ? round(Math.min(999, used / elapsed)) : null,
      });
    }
    const long = out.windows.find(w => w.long), short = out.windows.find(w => !w.long);
    if (!long) return { ...out, why: '没有读到有效的长窗口（用量不是合法数字，或已过重置时间）' };
    out.spendable = round(Math.max(0, out.keep - long.used));
    if (long.used >= out.keep) {
      const pace = long.projected === null ? '' : `；照现在的速度到重置时会用到约 ${long.projected}%`;
      return { ...out, verdict: '不派', why: `长窗口已用 ${long.used}%，到了保留线 ${out.keep}%${pace}` };
    }
    if (short && short.used >= SHORT_STOP) {
      return { ...out, verdict: '等重置', why: `短窗口已用 ${short.used}%，${short.hoursLeft} 小时后重置再派` };
    }
    if (long.projected !== null && long.projected >= out.keep) {
      return { ...out, verdict: '不闲', why: `照现在的速度到重置时会用到约 ${long.projected}%，自己就用得完；常浩点名要花才派` };
    }
    return {
      ...out, verdict: '可以派',
      why: long.projected === null
        ? `长窗口刚开始，已用 ${long.used}%`
        : `照现在的速度到重置时只会用到约 ${long.projected}%，离保留线 ${out.keep}% 还差 ${round(out.keep - long.projected)} 个点`,
    };
  });
}

export function render(rows, now = new Date()) {
  const lines = [`闲置额度读数（${now.toLocaleString('zh-CN', { hour12: false })}；长窗口用到保留线就停）`];
  for (const r of rows) {
    lines.push(`- ${r.name}：〔${r.verdict}〕${r.why}`);
    for (const w of r.windows) {
      lines.push(`    ${w.label}：已用 ${w.used}%，${w.hoursLeft} 小时后重置${w.long && r.spendable !== undefined ? `；到保留线还能花 ${r.spendable} 个点` : ''}`);
    }
  }
  return lines.join('\n');
}

if (process.argv[1] && fileURLToPath(import.meta.url) === fs.realpathSync(process.argv[1])) {
  const arg = k => { const i = process.argv.indexOf(k); return i > 0 ? process.argv[i + 1] : undefined; };
  const now = arg('--now') ? new Date(arg('--now')) : new Date();
  let readings;
  try {
    readings = JSON.parse(fs.readFileSync(arg('--file') ?? DEFAULT_FILE, 'utf8'));
  } catch (e) {
    console.error(`读不到额度快照：${e.code ?? e.message}。先打开驿窗，等它读一次额度。`);
    process.exit(1);
  }
  const rows = evaluate(readings, now);
  console.log(process.argv.includes('--json') ? JSON.stringify(rows, null, 2) : render(rows, now));
}
