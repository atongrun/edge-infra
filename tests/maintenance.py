"""Synthetic state files and subscriptions only. No host services are used."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('maintenance', Path(__file__).resolve().parents[1] / 'scripts/maintenance.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def document(names):
    return json.dumps({
        'proxies': [{'name': n, 'network': 'xhttp' if n in m.OPTIONAL else 'tcp'} for n in names],
        'proxy-groups': [{'type': 'fallback', 'name': '主链路', 'proxies': names}],
        'rules': ['MATCH,主链路'],
    }).encode()


class TestMaintenance(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.files = root
        self.path = root / 'sub.yaml'
        self.live = document(m.ORDERS[1])
        self.history = document(m.ORDERS[0] + sorted(m.OPTIONAL))
        self.four = document(m.FOUR)
        self.base = document(m.FOUR[1:])
        cfg = dict(REALITY=root / 'reality', EXTRA=root / 'extra', BASE=root / 'no-base',
                   STATE=root, CF=root / 'no-cf', RECORD=root / 'registered/record.json',
                   BACKUPS=root, HISTORY=root / 'backups')
        ctx = patch.multiple(m, **cfg)
        ctx.start()
        self.addCleanup(ctx.stop)
        for role, file, data in [('extra', m.EXTRA, self.four), ('reality', m.REALITY, self.base)]:
            d = root / ('edge-infra-' + role) / 'original'
            d.mkdir(parents=True)
            m.atomic(d / 'subscription.yaml', data)
            text = (f'BACKUP_DIR={d}\nSUBSCRIPTION_FILE={self.path}\n'
                    f'{m.ORIGINAL}={m.digest(data)}\n{m.INSTALLED}={m.digest(self.history)}\n')
            m.atomic(file, text.encode())
        self.ref = root / 'edge-infra-cloudflare/test/subscription.yaml'
        self.ref.parent.mkdir(parents=True)
        m.atomic(self.ref, self.history)
        m.atomic(self.path, self.live)

    def test_adoption_and_metadata_restore(self):
        before = m.current()
        with patch.object(m, 'subscription_path', return_value=self.path), patch.object(m, 'run'), \
                patch.object(m, 'runtime'), patch.object(m, 'verify_legacy'):
            m.operational('adopt', [])
            self.assertEqual(m.current(), before)
            m.operational('adopt', ['--yes'])
            m.check_chain(self.path, m.digest(self.base))
            after = m.current()
            self.assertEqual(m.env(after['reality.env'])[m.INSTALLED], m.digest(self.four))
            self.assertEqual(m.env(after['extra.env'])[m.INSTALLED], m.digest(self.live))
            m.operational('adopt', ['--yes'])
            self.assertEqual(after, m.current())
            save, = m.HISTORY.iterdir()
            m.operational('restore', [save.name])
            self.assertEqual(after, m.current())
            m.atomic(self.path, self.live + b' ')
            with self.assertRaises(m.Refusal):
                m.operational('restore', [save.name, '--yes'])
            m.atomic(self.path, self.live)
            m.operational('restore', [save.name, '--yes'])
            self.assertEqual(m.current(), before)
            self.assertEqual(self.path.read_bytes(), self.live)

    def test_failed_acceptance_undoes_all_state_writes(self):
        before = m.current()
        with self.assertRaises(m.Refusal):
            m.replace_records(before, m.plan(before, self.live),
                              lambda: m.require(False, 'injected failure'))
        self.assertEqual(m.current(), before)

    def test_preview_refuses_exposed_snapshot_dir_without_modifying_it(self):
        before = m.current()
        m.HISTORY.mkdir()
        m.HISTORY.chmod(0o755)
        with self.assertRaisesRegex(m.Refusal, '0700'):
            m.operational('adopt', [])
        self.assertEqual(m.HISTORY.stat().st_mode & 0o777, 0o755)
        self.assertFalse(m.RECORD.parent.exists())
        self.assertEqual(m.current(), before)
        self.assertEqual(list(m.HISTORY.iterdir()), [])

    def test_preview_refuses_a_dangling_link(self):
        m.HISTORY.symlink_to(self.files / 'missing')
        with self.assertRaises(m.Refusal):
            m.operational('adopt', [])

    def test_broken_handoff_and_damaged_history(self):
        with self.assertRaises(m.Refusal):
            m.check_chain(self.path, m.digest(self.base))
        m.atomic(self.ref, self.history + b' ')
        with self.assertRaises(m.Refusal):
            m.plan(m.current(), self.live)

    def test_no_blind_acceptance_of_other_drift(self):
        for names in m.ORDERS:
            m.validate_six(document(names), self.four, self.history)
        for case in ['endpoint', 'order', 'duplicate', 'rule', 'extra']:
            obj = json.loads(self.live)
            if case == 'endpoint':
                obj['proxies'][2]['server'] = 'changed.example.org'
            elif case == 'order':
                obj['proxy-groups'][0]['proxies'].reverse()
            elif case == 'duplicate':
                obj['proxies'].append(obj['proxies'][0])
            elif case == 'rule':
                obj['rules'] = ['MATCH,DIRECT']
            else:
                obj['proxies'][0]['type'] = 'changed'
            with self.subTest(case=case), self.assertRaises(m.Refusal):
                m.plan(m.current(), json.dumps(obj).encode())

    def test_handoff_rejects_changed_baseline_and_live_file(self):
        before = m.current()
        m.replace_records(before, m.plan(before, self.live), lambda: None)
        with self.assertRaises(m.Refusal):
            m.check_chain(self.path, '0' * 64)
        m.atomic(self.path, self.live + b' ')
        with self.assertRaises(m.Refusal):
            m.check_chain(self.path, m.digest(self.base))
        self.path.unlink()
        self.path.symlink_to(self.ref)
        with self.assertRaises(m.Refusal):
            m.check_chain(self.path)

    def test_duplicate_key_never_accepted(self):
        with self.assertRaises(m.Refusal):
            m.parse_document(b'proxy-groups: []\nproxy-groups: []\nproxies: []\n')


if __name__ == '__main__':
    unittest.main()
