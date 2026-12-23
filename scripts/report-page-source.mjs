// link.sh 的 report-page 分支。Hermes 可编辑技能，每个配置档只接触自己的构建副本。
import { createHash } from 'node:crypto';
import { cpSync, lstatSync, mkdirSync, readdirSync, readFileSync, readlinkSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const repo = dirname(dirname(fileURLToPath(import.meta.url)));
const src = join(repo, 'skills/report-page');
const stat = p => lstatSync(p, {throwIfNoEntry:false});
const fail = p => { throw new Error('保留现场，停止链接。请核对目录或本地变更 ' + p); };

function hash(p) {
  const s = stat(p);
  if (!s || (!s.isFile() && !s.isDirectory())) fail(p);
  const h = createHash('sha256');
  if (s.isFile()) h.update('file:').update(readFileSync(p));
  else {
    h.update('dir:');
    for (const name of readdirSync(p).sort()) h.update(name).update('\0').update(hash(join(p,name)));
  }
  return h.digest('hex');
}

function source(dst) {
  const entry = stat(dst);
  if (entry && !entry.isSymbolicLink()) fail(dst);
  const old = entry && resolve(dirname(dst),readlinkSync(dst));
  const rel = relative(process.env.HOME,dirname(dst)).split('\\').join('/');
  const profile = rel === '.hermes/skills' ? 'default' :
    rel === '.hermes/profiles/agumon/skills' ? 'agumon' : null;
  if (!profile) {
    if (rel.startsWith('.hermes/') || (old && old !== src)) fail(dst);
    return src;
  }
  let base = repo;
  for (const part of ['dist','report-page',profile]) {
    base = join(base,part);
    if (!stat(base)) mkdirSync(base);
    if (!stat(base)?.isDirectory()) fail(base);
  }
  if (old && (dirname(dirname(old))!==base || !stat(dirname(old))?.isDirectory() ||
      old!==join(base,hash(old),'report-page'))) fail(dst);
  const id = hash(src), version = join(base,id);
  if (!stat(version)) mkdirSync(version);
  if (!stat(version)?.isDirectory()) fail(version);
  const target = join(version,'report-page');
  if (!stat(target)) cpSync(src,target,{recursive:true,force:false,errorOnExist:true});
  if (hash(target)!==id) fail(target);
  return target;
}
console.log(source(resolve(process.argv[2])));
