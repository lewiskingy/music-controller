import json
import subprocess

import pytest

from scripts import gateway_candidate as candidate

SHA = 'a' * 40
DIGEST = 'sha256:' + 'b' * 64


@pytest.fixture
def record(tmp_path):
    (tmp_path / candidate.BUNDLE).write_bytes(b'example signed evidence')
    (tmp_path / candidate.MANIFEST).write_text(candidate.encode(SHA, DIGEST, tmp_path))
    return tmp_path


def test_verify_binds_identity_and_source(record, monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, 'run', lambda args, **kwargs: calls.append((args, kwargs)))
    assert candidate.verify(SHA, record) == f'{candidate.IMAGE}@{DIGEST}'
    (args, opts), = calls
    assert opts['check']
    assert args[:4] == ['gh', 'attestation', 'verify', f'oci://{candidate.IMAGE}@{DIGEST}']
    for flag, value in [('--source-digest', SHA), ('--source-ref', 'refs/heads/main'),
                        ('--signer-workflow', candidate.WORKFLOW), ('--repo', candidate.SOURCE)]:
        assert args[args.index(flag) + 1] == value


@pytest.mark.parametrize('field', ['commit', 'repository', 'platform', 'bundle', 'digest'])
def test_mismatches_rejected_before_verification(record, field, monkeypatch):
    monkeypatch.setattr(subprocess, 'run', lambda *a, **kw: pytest.fail('unexpected verifier'))
    path = record / candidate.MANIFEST
    data = json.loads(path.read_text())
    if field == 'bundle':
        (record / candidate.BUNDLE).write_bytes(b'changed')
    elif field == 'commit':
        data['source']['commit'] = 'f' * 40
    else:
        data['services'][candidate.SERVICE][field] = 'wrong'
    path.write_text(json.dumps(data, indent=2) + '\n')
    with pytest.raises(ValueError):
        candidate.verify(SHA, record)


def test_unverified_image_is_never_returned(record, monkeypatch):
    def reject(*args, **kwargs):
        raise subprocess.CalledProcessError(1, 'gh')
    monkeypatch.setattr(subprocess, 'run', reject)
    with pytest.raises(subprocess.CalledProcessError):
        candidate.verify(SHA, record)
