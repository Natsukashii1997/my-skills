"""Read two pinned Feishu reference documents into a fresh private directory."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

BASE = Path.home() / 'Library/Application Support/my-skills/trainee-landing'


class ReferenceErrorLocal(Exception):
    pass


def require(condition, message):
    if not condition:
        raise ReferenceErrorLocal(message)


def fetch():
    os.umask(0o077)
    settings = BASE / 'settings.json'
    for p in (BASE, settings):
        require(not p.is_symlink() and p.stat().st_uid == os.getuid() and
                p.stat().st_mode & 0o077 == 0, '私有目录或配置权限不符')
    cfg = json.loads(settings.read_text(encoding='utf-8'))
    refs = cfg['references']
    require(set(refs) == {'example', 'template'}, '须且仅可配置个人范本与通用模板')
    cli_dir = Path(cfg['cli_dir']).expanduser()
    require(cli_dir.is_absolute() and cli_dir.is_dir(), '配置档目录不可用')
    require(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]*', cfg['profile']), '配置档名称无效')
    for ref in refs.values():
        u = urlsplit(ref['url'])
        require(u.scheme == 'https' and re.fullmatch(r'[a-z0-9-]+\.feishu\.cn', u.netloc)
                and re.fullmatch(r'/(docx|wiki)/[A-Za-z0-9]+', u.path)
                and not u.query and not u.fragment and ref['title'], '基准链接或标题无效')
    require(len({urlsplit(v['url']).netloc for v in refs.values()}) == 1, '基准所在域不一致')
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('LARK_', 'LARKSUITE_', 'FEISHU_'))}
    env.update(LARKSUITE_CLI_CONFIG_DIR=str(cli_dir),
               LARKSUITE_CLI_NO_UPDATE_NOTIFIER='1', LARKSUITE_CLI_NO_SKILLS_NOTIFIER='1')

    def run(step, *args):
        result = subprocess.run(['lark-cli', '--profile', cfg['profile'], *args],
                                env=env, capture_output=True, timeout=90, check=False)
        require(result.returncode == 0, step + '失败，核对登录与读取范围')
        data = json.loads(result.stdout)
        require(data.get('ok') is not False, step + '未通过')
        return data

    bot = run('核验应用', 'api', 'GET', '/open-apis/bot/v3/info', '--as', 'bot')
    require(cfg['application'] and bot['data']['app_name'] == cfg['application'], '应用不符')
    status = run('核验用户', 'auth', 'status', '--json', '--verify')
    user = status['identities']['user']
    require(status['identity'] == 'user' and status['verified'] is True and
            user['available'] is True and cfg['user'] and user['userName'] == cfg['user'],
            '用户身份不符或未验证')
    docs = {}
    for role in ('template', 'example'):
        ref = refs[role]
        obj = run(role, 'docs', '+fetch', '--doc', ref['url'], '--detail', 'full', '--as', 'user')
        require(obj['ok'] and obj['identity'] == 'user', '回读身份不符')
        doc = obj['data']['document']
        root = ET.fromstring('<root>' + doc['content'] + '</root>')
        require(root.find('.//excerpt') is None and root.find('title') is not None and
                ''.join(root.find('title').itertext()).strip() == ref['title']
                and doc['document_id'] == ref['document_id'] and doc['revision_id'] and root.findall('table'),
                role + '标题、版本或完整性异常')
        docs[role] = doc
    require(len({d['document_id'] for d in docs.values()}) == 2, '基准重复')
    out = Path(tempfile.mkdtemp(prefix='sources-', dir=BASE))
    for name, doc in docs.items():
        (out / (name + '.json')).write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
        print(name, 'revision', doc['revision_id'])
    print(out)


if __name__ == '__main__':
    if len(sys.argv) != 1:
        sys.exit('此工具仅支持无参数读取两份基准')
    try:
        fetch()
    except (OSError, KeyError, TypeError, ET.ParseError, subprocess.SubprocessError,
            ValueError, AttributeError):
        sys.exit('基准读取不完整，请检查本地配置、CLI 状态与文档格式')
    except ReferenceErrorLocal as exc:
        sys.exit(str(exc))
