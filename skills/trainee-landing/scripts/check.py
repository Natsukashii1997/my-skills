"""Offline verification of native document snapshots. No writes, no document text on stdout."""
import argparse
from collections import Counter
import json
from pathlib import Path
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

HOME = Path.home() / 'Library/Application Support/my-skills/trainee-landing'


def text(x):
    return ''.join(x.itertext()).strip()


def load(path):
    obj = json.loads(path.read_text(encoding='utf-8'))
    if 'data' in obj:
        if obj.get('ok') is not True or obj.get('identity') != 'user':
            raise ValueError('回读状态或身份异常')
        obj = obj['data']['document']
    root = ET.fromstring('<root>' + obj['content'] + '</root>')
    if (not obj.get('document_id') or not obj.get('revision_id') or root.find('.//excerpt') is not None
            or root.find('title') is None or root.find('title').get('id') != obj['document_id']):
        raise ValueError('非完整文档')
    return root, obj['document_id'], obj['revision_id']


def widths(table):
    return tuple(c.get('width', '') for c in table.findall('./colgroup/col'))


def header(table):
    return tuple(text(x) for x in table.findall('./thead/tr/th'))


def compare(before, after, allowed, added):
    old, old_id, old_rev = load(before)
    new, new_id, new_rev = load(after)
    if old_id != new_id or int(new_rev) <= int(old_rev):
        return ['目标身份或修订号错误']
    def blocks(root):
        result = {x.get('id'): ET.tostring(x, encoding='unicode') for x in root}
        if len(result) != len(root) or not all(result):
            raise ValueError('块身份缺失或重复')
        return result
    a, b = blocks(old), blocks(new)
    if (not allowed <= a.keys() or added != b.keys() - a.keys() or len(allowed) == len(a)
            or not allowed and not added or any(a[k] == b.get(k) for k in allowed)):
        return ['新旧块与授权清单不符']
    expected = [(k, v) for k, v in a.items() if k not in allowed]
    actual = [(k, v) for k, v in b.items() if k not in allowed and k not in added]
    if expected != actual:
        return ['范围外块的顺序、内容或样式变化']
    return []


def inspect(path, folder, mode):
    spec = json.loads((HOME / 'spec.json').read_text(encoding='utf-8'))
    cfg = json.loads((HOME / 'settings.json').read_text(encoding='utf-8'))
    refs = {}
    for key in ('template', 'example'):
        root, uid, _ = load(folder / (key + '.json'))
        if uid != cfg['references'][key]['document_id']:
            raise ValueError('对照文件身份不符')
        refs[key] = root
    r, uid, rev = load(path)
    errors = []
    def check(condition, label):
        if not condition:
            errors.append(label)
    h = [text(x) for x in r.findall('h1')]
    ch = spec['chapters']
    check([v[:2] for v in h[:len(ch)]] == ch, '章节顺序')
    if mode == 'personal':
        check(len(h) == len(ch), '个人版章节数')
        check(all(x not in text(r) for x in spec['personal_exclude']), '个人版残留管理说明')
        check(all(x in text(r) for x in spec['personal_required']), '个人版关键内容缺失')
    else:
        check(len(h) == len(refs['template'].findall('h1')), '模板章节数')
    icons = Counter(x.get('emoji') for x in r.findall('callout'))
    check(not (Counter(spec['required_icons']) - icons), '高亮块类型或数量')
    check(bool(r.findall('checkbox')), '原生任务框')
    anchors = {x.get('id'): x for x in r if x.get('id')}
    host = urlsplit(cfg['references']['template']['url']).netloc
    links = Counter()
    for i, (key, minimum) in enumerate(spec['nav'].items(), 1):
        nav = [x for x in r if x.tag == 'p' and x.find('b') is not None
               and text(x.find('b')) == key]
        check(len(nav) == 1 and list(r).index(nav[0]) < 14, '导航位置 ' + str(i))
        if not nav:
            continue
        routes = nav[0].findall('.//a')
        check(len(routes) >= minimum, '导航数量 ' + str(i))
        for a in routes:
            url = urlsplit(a.get('href', ''))
            target = anchors.get(url.fragment)
            check(url.scheme == 'https' and url.netloc == host and url.path == '/docx/' + uid
                  and target is not None, '跨文档或失效锚点 ' + str(i))
            if text(a) in spec['record_links']:
                links[text(a)] += 1
                check(target is not None and target.tag == 'h3' and
                      text(target).startswith(spec['record_links'][text(a)]), '记录导航错位')
    check(links == Counter(spec['record_links'].keys()), '记录入口不齐或重复')
    patterns = {widths(x) for src in refs.values() for x in src.findall('table')}
    tables = r.findall('table')
    check(bool(tables), '无原生表格')
    for n, tab in enumerate(tables, 1):
        label = '表 ' + str(n) + ' '
        w = widths(tab)
        head = tab.findall('./thead/tr/th')
        rows = tab.findall('./tbody/tr')
        same_header = {widths(x) for src in refs.values() for x in src.findall('table')
                       if header(x) == header(tab)}
        check(w in (same_header or patterns) and w and len(w) == len(head), label + '列宽或表头结构')
        check(all(x.get('background-color') == spec['header'] and x.get('vertical-align') == 'middle'
                  and x.find('.//b') is not None for x in head), label + '表头底色、对齐或加粗')
        check(rows and all(len(row) == len(w) and len(row) and row[0].find('.//b') is not None
                           and all(x.tag == 'td' and x.get('vertical-align') == 'middle'
                                   for x in row) for row in rows), label + '正文列数、对齐或首列加粗')
    for n, (key, minimum) in enumerate(spec['tables'].items(), 1):
        def find(src):
            return [x for x in src.findall('table') if header(x)[:1] == (key,)]
        baseline = find(refs['template'])
        matched = find(r)
        check(len(matched) == len(baseline) == 1 and header(matched[0]) == header(baseline[0])
              and widths(matched[0]) == widths(baseline[0])
              and len(matched[0].findall('./tbody/tr')) >= minimum, '反馈表 ' + str(n))
    fields = [x for x in r.findall('.//u/span') if x.get('background-color') == spec['mark']]
    check(len(fields) > 0 and text(r).count('［') == text(r).count('］') ==
          sum(text(x).count('［') for x in fields)
          and all(text(x).startswith('［') and text(x).endswith('］') for x in fields),
          '待填字段的高亮和下划线')
    print('修订', rev, '一级标题', len(h), '原生表', len(tables), '标记字段', len(fields),
          '反馈入口', sum(links.values()))
    return errors


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='action', required=True)
    p = sub.add_parser('layout')
    p.add_argument('mode', choices=['template', 'personal'])
    p.add_argument('references', type=Path)
    p.add_argument('snapshot', type=Path)
    p = sub.add_parser('diff')
    p.add_argument('before', type=Path)
    p.add_argument('after', type=Path)
    p.add_argument('--edited', nargs='*', default=[])
    p.add_argument('--added', nargs='*', default=[])
    args = ap.parse_args()
    if args.action == 'layout':
        errors = inspect(args.snapshot, args.references, args.mode)
    else:
        errors = compare(args.before, args.after, set(args.edited), set(args.added))
    if errors:
        raise SystemExit('未通过：' + '、'.join(errors))
    print('机械检查通过，内容、按用途逐表核对及客户端显示另验')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, ET.ParseError, KeyError, TypeError, IndexError, AttributeError):
        raise SystemExit('中止，核对输入快照、配置或 XML 结构')
