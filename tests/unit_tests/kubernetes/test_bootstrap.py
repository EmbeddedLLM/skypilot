"""Exercise the rendered Kubernetes bootstrap without root or a cluster."""
import pathlib
import shutil
import subprocess

import pytest
import yaml

from sky.utils import common_utils

_PACKAGES = {
    'rsync', 'curl', 'wget', 'netcat-traditional', 'gcc', 'patch', 'pciutils',
    'openssh-server'
}


def _render_ssh_step(root: pathlib.Path, mask: bool) -> str:
    config = root / 'cluster.yml'
    common_utils.fill_template(
        'kubernetes-ray.yml.j2', {
            'num_nodes': 1,
            'labels': {},
            'credentials': {},
            'k8s_env_vars': {},
            'k8s_resource_key': None,
            'k8s_spot_label_key': None,
            'k8s_topology_label_key': None,
            'k8s_acc_label_key': None,
            'k8s_fuse_device_required': mask,
            'k8s_fusermount_shared_dir': '/var/run/fusermount',
        }, str(config))
    nodes = yaml.safe_load(config.read_text())['available_node_types']
    spec = nodes['ray_head_default']['node_config']['spec']
    return spec['containers'][0]['args'][0].split('# STEP 2:')[0]


def _bootstrap(root, *, fuse='fuse', missing=(), fail='', mask=False):
    # Only expose harmless utilities and redirect the pod's absolute paths.
    step = _render_ssh_step(root, mask)
    for directory in ('tmp', 'etc/ssh', 'bin', 'var/run/fusermount'):
        (root / directory).mkdir(parents=True)
    for directory in ('tmp', 'etc', 'var', 'bin'):
        step = step.replace(f'/{directory}/', f'{root}/{directory}/')
    for tool in ('cat', 'cp', 'date', 'false', 'grep', 'ln', 'mkdir', 'seq',
                 'touch', 'true', 'whoami'):
        source = shutil.which(tool)
        assert source, tool
        (root / 'bin' / tool).symlink_to(source)
    packages = _PACKAGES.difference(missing)
    if fuse:
        packages.add('fuse' if fuse == 'fuse' else 'fuse3')
        helper = 'fusermount' if fuse == 'fuse' else 'fusermount3'
        (root / 'bin' / helper).symlink_to('false')
        if fuse == 'ubuntu-fuse3':
            (root / 'bin/fusermount').symlink_to('fusermount3')
    (root / 'packages').write_text(''.join(f'ii  {p}  1\n' for p in packages))
    # The original helper fails. Only calls through the shim can succeed.
    (root / 'var/run/fusermount/fusermount-shim').symlink_to(root / 'bin/true')
    stubs = """
    id() { echo 0; }
    dpkg() { cat "$HOME/packages"; }
    apt-get() {
        echo "$*" >> "$HOME/apt"
        [[ "$1" != "$FAIL" ]]
    }
    sleep() { :; }
    chown() { :; }
    chmod() { :; }
    sed() { [[ "$*" != *".profile" ]]; }
    ssh-keygen() { :; }
    service() {
        if [[ "$MASK" == True ]]; then
            fusermount -V && fusermount3 -V || return 1
        fi
        [[ "$FAIL" != ssh ]]
    }
    """
    result = subprocess.run(
        ['/bin/bash', '-c', stubs + step + '\nwait "$!"'],
        cwd=root,
        env={
            'PATH': str(root / 'bin'),
            'HOME': str(root),
            'FAIL': fail,
            'MASK': str(mask)
        },
        capture_output=True,
        text=True,
        timeout=10,
        check=False)
    completed = (root / 'tmp/apt_ssh_setup_complete').exists()
    failed = (root / 'tmp/apt-ssh-setup.failed').exists()
    expected = (1, False, True) if fail else (0, True, False)
    assert (result.returncode, completed, failed) == expected, result.stdout
    log = root / 'apt'
    return log.read_text().splitlines() if log.exists() else []


@pytest.mark.parametrize('fuse', ['fuse', 'fuse3', 'ubuntu-fuse3'])
def test_prepared_image(tmp_path, fuse):
    """Skip APT and mask both helper names before starting SSH."""
    assert not _bootstrap(tmp_path, fuse=fuse, mask=True)
    assert not (tmp_path / 'etc/apt').exists()
    saved = tmp_path / 'bin/fusermount-original'
    assert saved.read_bytes() == (tmp_path / 'bin/false').read_bytes()


def test_missing_packages(tmp_path):
    """A stock image needs one refresh and one FUSE implementation."""
    calls = _bootstrap(tmp_path, fuse=None, missing=_PACKAGES)
    assert calls.count('update') == 1
    installed = ' '.join(calls).split()
    assert {
        'rsync', 'curl', 'wget', 'netcat-openbsd', 'patch', 'openssh-server',
        'gcc', 'pciutils'
    } <= set(installed)
    assert len({'fuse', 'fuse3'}.intersection(installed)) == 1


def test_optional_package_only(tmp_path):
    """An image missing only pciutils still refreshes the index once."""
    calls = _bootstrap(tmp_path, missing=['pciutils'])
    assert len(calls) == 2 and calls[0] == 'update'
    assert calls[1].endswith(' pciutils')


@pytest.mark.parametrize('fail', ['update', 'install', 'ssh'])
def test_bootstrap_failure(tmp_path, fail):
    """Exhausted retries and failed SSH startup must never report success."""
    calls = _bootstrap(tmp_path, missing=['openssh-server'], fail=fail)
    if fail == 'update':
        assert calls == ['update'] * 3
    elif fail == 'install':
        assert sum(call.startswith('install ') for call in calls) == 3
