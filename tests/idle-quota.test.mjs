import test from 'node:test';
import assert from 'node:assert/strict';
import { evaluate, render, KEEP } from '../skills/idle-quota/scripts/quota.mjs';

const NOW = new Date('2026-12-04T12:00:00Z');
const WEEK = 604800, FIVE = 18000;
const q = (label, used, resetAt, dur, extra = {}) => ({ shortLabel: label, usedPercent: used, resetAt, windowDurationSeconds: dur, ...extra });
// 周窗口 12-06 12:00 重置：到 NOW 已过 5/7
const codex = (weekly, five = 10, checkedAt = '2026-12-04T11:50:00Z') => ({
  provider: 'codex', checkedAt,
  quotas: [q('5h', five, '2026-12-04T14:00:00Z', FIVE), q('Weekly', weekly, '2026-12-06T12:00:00Z', WEEK)],
});
const row = (readings, id) => evaluate(readings, NOW).find(r => r.provider === id);

test('周额度用得慢：可以派，并算出到保留线还能花多少', () => {
  const r = row({ providers: [codex(30)] }, 'codex');
  assert.equal(r.verdict, '可以派');
  assert.equal(r.spendable, KEEP.codex - 30);
  assert.equal(r.windows.find(w => w.long).projected, 42);
});

test('照现在的速度自己就用得完：不闲', () => {
  assert.equal(row({ providers: [codex(60)] }, 'codex').verdict, '不闲'); // 60 ÷ 5/7 = 84 ≥ 80
});

test('到了保留线：不派，哪怕 5 小时窗口是空的', () => {
  const r = row({ providers: [codex(80, 0)] }, 'codex');
  assert.equal(r.verdict, '不派');
  assert.equal(r.spendable, 0);
});

test('5 小时窗口快满：等重置', () => {
  assert.equal(row({ providers: [codex(30, 85)] }, 'codex').verdict, '等重置');
});

test('快照过期、没有这一家、用量不合法、已过重置时间：一律未核实，不当成有额度', () => {
  assert.equal(row({ providers: [codex(30, 10, '2026-12-03T11:00:00Z')] }, 'codex').verdict, '未核实');
  assert.equal(row({ providers: [] }, 'codex').verdict, '未核实');
  assert.equal(row({}, 'antigravity').verdict, '未核实');
  const bad = codex(30);
  bad.quotas[1].usedPercent = '30';
  assert.equal(row({ providers: [bad] }, 'codex').verdict, '未核实');
  const past = codex(30);
  past.quotas[1].resetAt = '2026-12-04T11:00:00Z';
  assert.equal(row({ providers: [past] }, 'codex').verdict, '未核实');
});

test('Antigravity 只看 Gemini 自己的额度，借用 Claude、GPT 的那两行不算', () => {
  const r = row({ providers: [{
    provider: 'antigravity', checkedAt: '2026-12-04T11:50:00Z',
    quotas: [
      q('Gemini 7d', 0.07, '2026-12-08T08:00:00Z', WEEK, { modelFamilies: ['gemini'] }),
      q('Gemini 5h', 0.3, '2026-12-04T13:00:00Z', FIVE, { modelFamilies: ['gemini'] }),
      q('3rd-party 7d', 99, '2026-12-08T08:00:00Z', WEEK, { modelFamilies: ['claude', 'gpt'] }),
    ],
  }] }, 'antigravity');
  assert.equal(r.verdict, '可以派');
  assert.equal(r.windows.length, 2);
  assert.equal(r.spendable, 89.9);
});

test('窗口刚开始不外推', () => {
  const fresh = codex(1);
  fresh.quotas[1].resetAt = '2026-12-11T06:00:00Z'; // 才过了 6 小时
  const r = row({ providers: [fresh] }, 'codex');
  assert.equal(r.windows.find(w => w.long).projected, null);
  assert.equal(r.verdict, '可以派');
});

test('给人看的输出不带账号', () => {
  const text = render(evaluate({ providers: [{ ...codex(30), account: 'someone@example.com' }] }, NOW), NOW);
  assert.ok(!text.includes('example.com'));
  assert.match(text, /Codex：〔可以派〕/);
});
