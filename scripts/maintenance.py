#!/usr/bin/env python3
"""Inspect managed and legacy hosts; adopt only a proven six-node revision."""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import signal
import stat
import subprocess
import sys
import tempfile

STATE = Path('/var/lib')
BACKUPS = Path('/var/backups')
BIN = Path('/usr/local/sbin')
HERE = Path(__file__).resolve().parent
RECORD = STATE / 'edge-infra-adopted/record.json'
REALITY = STATE / 'edge-infra-reality/state.env'
EXTRA = STATE / 'edge-infra-extra/state.env'
BASE = STATE / 'edge-infra/state.env'
CF = STATE / 'edge-infra-cloudflare'
HISTORY = BACKUPS / 'edge-infra-maintenance'
INSTALLED = 'INSTALLED_SUBSCRIPTION_SHA256'
ORIGINAL = 'BASELINE_SUBSCRIPTION_SHA256'
FOUR = ['DediOne-' + n for n in ('Reality', 'Trojan', 'HY2', 'HY2-Hop')]
TAIL = ['DediOne-AnyTLS', 'DediOne-TUIC']
ORDERS = [FOUR + TAIL, FOUR[:2] + TAIL[:1] + FOUR[2:] + TAIL[1:]]
OPTIONAL = {'DediOne-Cloudflare', 'DediOne-CF-Tunnel'}


class Refusal(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Refusal(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path, private=True):
    s = path.lstat()
    require(stat.S_ISREG(s.st_mode) and path.resolve() == path and
            s.st_uid == os.geteuid() and s.st_nlink == 1 and
            s.st_size <= 2**22 and not s.st_mode & (0o077 if private else 0o027),
            'unsafe file, permissions or ownership')
    return path.read_bytes()


def env(data):
    result = {}
    for line in data.decode().splitlines():
        key, sep, value = line.partition('=')
        require(sep and re.fullmatch('[A-Z0-9_]+', key) and key not in result,
                'invalid or duplicate state entry')
        words = shlex.split(value)
        require(len(words) <= 1, 'invalid state value')
        result[key] = words[0] if words else ''
    return result


def baseline(info, component):
    root = BACKUPS / ('edge-infra-' + component)
    parent = Path(info['BACKUP_DIR'])
    require(parent.parent == root, 'unexpected baseline location')
    raw = read(parent / 'subscription.yaml')
    require(digest(raw) == info[ORIGINAL], 'damaged ' + component + ' recovery file')
    return raw


def check_chain(path, original=None):
    """Require continuity from the immutable base to the last publisher."""
    live = digest(read(path, False))
    r = env(read(REALITY))
    require(path == Path(r['SUBSCRIPTION_FILE']), 'Reality owns a different subscription')
    baseline(r, 'reality')
    if original is not None:
        require(r[ORIGINAL] == original, 'Reality baseline differs from base manifest')
    expected = r[INSTALLED]
    if EXTRA.exists() or EXTRA.is_symlink():
        x = env(read(EXTRA))
        baseline(x, 'extra')
        require(path == Path(x['SUBSCRIPTION_FILE']) and x[ORIGINAL] == expected,
                'broken Reality to Extra handoff')
        expected = x[INSTALLED]
    require(live == expected, 'subscription drift')


def parse_document(data):
    import yaml

    class Strict(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            out = super().construct_mapping(node, deep)
            require(len(out) == len(node.value), 'duplicate YAML key')
            return out

        def compose_node(self, parent, index):
            require(not self.check_event(yaml.AliasEvent), 'unexpected YAML alias')
            return super().compose_node(parent, index)

    doc = yaml.load(data, Loader=Strict)
    nodes = doc.pop('proxies')
    groups = doc['proxy-groups']
    require(len(groups) == 1 and groups[0].get('type') == 'fallback' and
            groups[0].get('name') == '主链路', 'unexpected subscription group')
    order = groups[0].pop('proxies')
    by_name = {n['name']: n for n in nodes}
    require(len(nodes) == len(by_name) == len(order) and set(order) == set(by_name),
            'unexpected, duplicate or unreferenced node')
    return doc, by_name, order


def validate_six(live, four, trusted):
    policy, nodes, order = parse_document(live)
    require(order in ORDERS, 'unreviewed six-node order')
    for source, kind in ((four, 'baseline'), (trusted, 'history')):
        rules, old, names = parse_document(source)
        if kind == 'baseline':
            require(names == FOUR, 'unexpected recovery order')
        else:
            omitted = set(old) - set(nodes)
            require(set(nodes) <= set(old) and omitted <= OPTIONAL and
                    all(old[n].get('network') == 'xhttp' for n in omitted),
                    'unrecognized history')
        require(rules == policy and all(old[n] == nodes[n] for n in old.keys() & nodes.keys()),
                'node settings or rules differ from the trusted snapshot')


def atomic(path, data):
    fd, name = tempfile.mkstemp(dir=path.parent, prefix='.edge-state-')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def check_private_dir(path):
    if not path.exists() and not path.is_symlink():
        parent = path.parent.lstat()
        require(path.parent.resolve() == path.parent and stat.S_ISDIR(parent.st_mode) and
                parent.st_uid == os.geteuid() and not parent.st_mode & 0o022 and
                os.access(path.parent, os.W_OK | os.X_OK), 'unsafe maintenance parent directory')
        return
    st = path.lstat()
    require(path.resolve() == path and stat.S_ISDIR(st.st_mode) and
            st.st_uid == os.geteuid() and stat.S_IMODE(st.st_mode) == 0o700,
            'maintenance directory must be a private directory with mode 0700')


def private_dir(path):
    check_private_dir(path)
    path.mkdir(mode=0o700, exist_ok=True)
    check_private_dir(path)


def encoded(obj):
    return (json.dumps(obj, sort_keys=True) + '\n').encode()


def snapshot(files, subscription):
    private_dir(HISTORY)
    dest = Path(tempfile.mkdtemp(prefix='metadata-', dir=HISTORY))
    hashes = {}
    for key, data in files.items():
        if data is not None:
            atomic(dest / key, data)
            hashes[key] = digest(data)
    atomic(dest / 'manifest.json', encoded(dict(files=hashes, subscription=digest(subscription))))
    print('Maintenance snapshot:', dest.name, flush=True)
    return dest


def current():
    return {'reality.env': read(REALITY), 'extra.env': read(EXTRA),
            'record.json': read(RECORD) if RECORD.exists() or RECORD.is_symlink() else None}


def replace_records(old, new, validate):
    paths = {'reality.env': REALITY, 'extra.env': EXTRA, 'record.json': RECORD}
    changed = []
    private_dir(RECORD.parent)
    require(current() == old, 'concurrent state change')
    try:
        for key, path in paths.items():
            if new[key] != old[key]:
                changed.append(key)
                if new[key] is None:
                    path.unlink()
                else:
                    atomic(path, new[key])
        validate()
    except BaseException:
        for key in reversed(changed):
            if old[key] is None:
                paths[key].unlink(missing_ok=True)
            else:
                atomic(paths[key], old[key])
        raise


def update_hash(data, value):
    result, count = re.subn(rb'(?m)^INSTALLED_SUBSCRIPTION_SHA256=[a-f0-9]{64}$',
                            INSTALLED.encode() + b'=' + value.encode(), data)
    require(count == 1, 'missing or invalid installed digest')
    return result


def plan(files, live):
    r = env(files['reality.env'])
    x = env(files['extra.env'])
    require(x['SUBSCRIPTION_FILE'] == r['SUBSCRIPTION_FILE'], 'different overlay targets')
    baseline(r, 'reality')
    four = baseline(x, 'extra')
    if digest(live) == x[INSTALLED] and x[ORIGINAL] == r[INSTALLED]:
        trusted = live
    else:
        require(x[INSTALLED] == r[INSTALLED], 'inconsistent overlay history')
        trusted = None
        for candidate in (BACKUPS / 'edge-infra-cloudflare').glob('*/subscription.yaml'):
            if candidate.is_symlink() or candidate.stat().st_size > 2**22:
                continue
            if candidate.resolve() == candidate and digest(candidate.read_bytes()) == x[INSTALLED]:
                trusted = read(candidate)
                break
        require(trusted is not None, 'no matching private historical snapshot')
    validate_six(live, four, trusted)
    return {'reality.env': update_hash(files['reality.env'], digest(four)),
            'extra.env': update_hash(files['extra.env'], digest(live)),
            'record.json': encoded({'layout': 'legacy', 'schema': 1})}


def run(*args, timeout=30):
    result = subprocess.run(args, capture_output=True, timeout=timeout, check=False)
    require(result.returncode == 0, 'check failed: ' + Path(args[0]).name)
    return result.stdout.decode(errors='replace').strip()


def subscription_path():
    s = env(read(REALITY))
    path = Path(s['SUBSCRIPTION_FILE'])
    require(path.is_absolute() and path.parent in
            (Path('/var/www/sub'), Path('/var/www/edge-infra-subscription'),
             Path('/var/www/subscription')), 'unsupported subscription directory')
    info = path.lstat()
    require(info.st_gid == int(s['SUBSCRIPTION_GID']) and
            stat.S_IMODE(info.st_mode) == int(s['SUBSCRIPTION_MODE'], 8),
            'subscription metadata mismatch')
    return path


def report_subscription(path):
    raw = read(path, False)
    names = re.findall(r'^  - DediOne-([A-Za-z0-9-]+)$', raw.decode(), re.M)
    known = set(FOUR + TAIL) | OPTIONAL
    require(names and all('DediOne-' + n in known for n in names), 'unknown subscription nodes')
    print('Published order:', ' -> '.join(names))
    check_chain(path)
    print('Subscription and recovery digests OK')


def unit(name):
    run('systemctl', 'is-active', '--quiet', name)
    run('systemctl', 'is-enabled', '--quiet', name)
    print(name, 'active, enabled')


def running(name, binary):
    pid = run('systemctl', 'show', name, '-p', 'MainPID', '--value')
    require(pid.isdigit() and int(pid) > 0 and Path('/proc', pid, 'exe').samefile(binary),
            'running binary differs from disk: ' + name)


def runtime():
    run('nginx', '-t')
    for name in ('nginx.service', 'certbot.timer', 'edge-infra-traffic.timer'):
        unit(name)
    for name in ('sing-box', 'sing-box-trojan', 'sing-box-reality', 'sing-box-extra'):
        unit(name + '.service')
        running(name, '/usr/local/bin/sing-box')
    print('sing-box', run('/usr/local/bin/sing-box', 'version').splitlines()[0].split()[-1])
    unit('hy2-port-hopping.service')
    require('redirect to :443' in run('nft', 'list', 'table', 'inet', 'edge_hy2_port_hopping'),
            'missing hopping redirect')
    cert = env(read(EXTRA))['CERT_PATH']
    run('openssl', 'x509', '-checkend', '604800', '-noout', '-in', cert)
    print('Edge certificate valid beyond 7 days')
    output = run(BIN / 'edge-infra-traffic', 'verify')
    usage = re.search(r'upload=(\d+); download=(\d+); total=(\d+)', output)
    require(usage, 'invalid traffic report')
    upload, download, total = map(int, usage.groups())
    print('Traffic (GiB): %.2f / %.2f' % ((upload + download) / 2**30, total / 2**30))
    if (CF / 'state.env').exists():
        unit('edge-infra-xray-cf.service')
        binary = '/usr/local/lib/edge-infra-cloudflare/xray'
        running('edge-infra-xray-cf', binary)
        print('Xray', run(binary, 'version').split()[1])
        run(HERE / 'cloudflare-overlay.sh', 'verify')
    if (STATE / 'edge-infra-nowhere/state.env').exists():
        unit('edge-infra-nowhere.service')
        run(BIN / 'edge-infra-nowhere', 'verify')


def verify_legacy():
    runtime()
    report_subscription(subscription_path())
    for tool in ('reality-overlay.sh', 'extra-overlay.sh'):
        run(HERE / tool, 'verify', timeout=60)
    print('Local checks passed. Verify external traffic separately.')


def operational(command, args):
    require(not BASE.exists() and not BASE.is_symlink(), 'legacy operation on a managed installation')
    require(not (CF / 'subscription-transaction.env').exists() and
            not (STATE / 'edge-infra-sing-box-upgrade').exists(), 'pending transaction')
    check_private_dir(HISTORY)
    check_private_dir(RECORD.parent)
    path = subscription_path()
    old = current()
    live = read(path, False)
    if command == 'backup':
        require(not args, 'usage: backup')
        snapshot(old, live)
        return
    if command == 'adopt':
        require(args in ([], ['--yes']), 'usage: adopt [--yes]')
        require(not Path('/usr/local/bin/sing-box').is_symlink(), 'unsupported installation')
        new = plan(old, live)
        # The parent already holds the upgrade lock. Run only the read-only
        # checks here, without trying to acquire the same lock a second time.
        run('/bin/bash', '-c', 'source "$1"; preflight', 'preflight',
            HERE / 'upgrade-sing-box.sh')
        runtime()
        print('Verified six retained nodes, unchanged rules and recovery lineage.')
        if old == new:
            verify_legacy()
            print('Already adopted')
            return
    else:
        require(len(args) in (1, 2) and args[1:] in ([], ['--yes']) and
                re.fullmatch('metadata-[a-zA-Z0-9_-]+', args[0]), 'usage: restore SNAPSHOT [--yes]')
        src = HISTORY / args[0]
        check_private_dir(src)
        manifest = json.loads(read(src / 'manifest.json'))
        require(digest(live) == manifest['subscription'], 'live subscription changed since snapshot')
        hashes = manifest['files']
        require({'extra.env', 'reality.env'} <= hashes.keys() <= old.keys(), 'invalid recovery file set')
        new = {k: read(src / k) if k in hashes else None for k in old}
        require(all(digest(new[k]) == v for k, v in hashes.items()), 'snapshot checksum mismatch')
        for k in ('extra.env', 'reality.env'):
            require(update_hash(new[k], env(old[k])[INSTALLED]) == old[k],
                    'unrelated state changed since snapshot')
        print('Snapshot matches the unchanged subscription. Restore affects metadata only.')
    if '--yes' not in args:
        print('Dry run. Use --yes to apply.')
        return
    snapshot(old, live)

    def verify():
        require(current() == new and read(path, False) == live, 'unexpected change during operation')
        if command == 'adopt':
            verify_legacy()

    def interrupted(_number, _frame):
        raise Refusal('interrupted during metadata update')

    with contextlib.ExitStack() as cleanup:
        for sig in (signal.SIGHUP, signal.SIGTERM):
            cleanup.callback(signal.signal, sig, signal.signal(sig, interrupted))
        replace_records(old, new, verify)
    print(command, 'complete; no subscription or service changes')


def main(argv):
    os.umask(0o077)
    require(os.geteuid() == 0, 'root required')
    cmd, *args = argv
    if cmd == 'check-chain':
        check_chain(Path(sys.stdin.readline().rstrip('\n')), args[0])
        return
    if cmd in ('adopt', 'backup', 'restore'):
        with contextlib.ExitStack() as locks:
            for suffix in ('', '-reality', '-extra', '-cloudflare', '-sing-box-upgrade'):
                fd = locks.enter_context(open('/run/lock/edge-infra' + suffix + '.lock', 'a'))
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            operational(cmd, args)
        return
    require(not args, 'unexpected arguments')
    if cmd == 'subscription':
        if REALITY.exists():
            report_subscription(subscription_path())
        else:
            require(BASE.is_file(), 'missing base state')
            run(BIN / 'edge-infra', 'verify')
            print('Base subscription verified')
    elif cmd in ('doctor', 'verify', 'status', 'health'):
        if BASE.exists():
            require(cmd == 'doctor', 'use the base CLI for managed installations')
            run(BIN / 'edge-infra', 'health', timeout=90)
            print('Managed base and installed overlays verified')
        else:
            if RECORD.exists():
                require(json.loads(read(RECORD)) == {'layout': 'legacy', 'schema': 1},
                        'unrecognized adoption record')
            print('Layout: legacy', '(adopted)' if RECORD.exists() else '(unregistered)')
            verify_legacy()
    else:
        raise Refusal('unknown maintenance command')


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except Refusal as exc:
        sys.exit('edge-infra: ' + str(exc))
    except Exception as exc:
        # Parser exceptions and command arguments can contain sensitive values.
        sys.exit('edge-infra: maintenance failed (' + type(exc).__name__ + ')')
