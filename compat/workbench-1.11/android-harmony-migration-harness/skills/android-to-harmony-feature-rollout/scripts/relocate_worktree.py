"""Local operator utility. Stop workers before use; never exposed as an Agent tool."""
import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess

H = runpy.run_path(str(Path(__file__).with_name('migration_harness.py')))


def relocate(run_dir: Path, target: Path, node: str):
    run_dir = run_dir.resolve(strict=True)
    if not target.is_absolute():
        raise ValueError('Destination must be absolute')
    target = target.resolve(strict=False)
    manifest = H['read_json'](run_dir / 'manifest.json')
    source = Path(manifest['harmony']['root'])
    if target == source or source in target.parents or target in source.parents:
        raise ValueError('Destination must be separate from the existing worktree')
    state_file = run_dir / 'source-relocation.json'
    with H['locked_run'](run_dir):
        events = H['read_journal'](run_dir)
        latest = {e['operation_id']: e for e in events}
        if any(e['status'] not in ('committed', 'failed', 'rolled_back') for e in latest.values()):
            raise ValueError('Unsettled Harness operation; cannot relocate')
        if state_file.exists():
            state = H['read_json'](state_file)
            if state['target'] != str(target) or state['source'] != str(source):
                raise ValueError('Existing relocation uses a different destination')
        else:
            if source.resolve(strict=True) != source or not (source / '.git').is_file() or target.exists():
                raise ValueError('Expected an unmoved linked worktree and an unused destination')
            admin = Path(H['run_git'](source, 'rev-parse', '--absolute-git-dir')).resolve()
            if (admin / 'migration-harness-source-location.json').exists():
                raise ValueError('A prior relocation exists; explicit recovery required')
            state = {'schema_version': 1, 'source': str(source), 'target': str(target),
                     'before': H['repo_snapshot'](str(source), manifest['artifact_root']),
                     'git_dir': str(admin), 'common_dir': H['run_git'](source, 'rev-parse', '--path-format=absolute', '--git-common-dir'),
                     'locked': (admin / 'locked').exists(), 'created_at': H['utc_now'](), 'status': 'prepared',
                     'ledgers': {name: H['file_sha256'](run_dir / name) for name in H['ARTIFACTS'].values()}}
            H['atomic_json_write'](state_file, state)
        admin = Path(state['git_dir'])
        common = Path(state['common_dir'])
        if not target.exists():
            if H['repo_snapshot'](str(source), manifest['artifact_root']) != state['before']:
                raise ValueError('Source changed after relocation was prepared')
            target.parent.mkdir(parents=True, exist_ok=True)
            if (admin / 'locked').exists():
                H['run_git'](common, 'worktree', 'unlock', str(source))
            try:
                H['run_git'](common, 'worktree', 'move', str(source), str(target))
            except BaseException:
                if source.exists() and state['locked']:
                    H['run_git'](common, 'worktree', 'lock', str(source))
                raise
        if Path(H['run_git'](target, 'rev-parse', '--absolute-git-dir')).resolve() != admin:
            raise ValueError('Destination belongs to another worktree')
        if state['locked'] and not (admin / 'locked').exists():
            H['run_git'](common, 'worktree', 'lock', str(target))
        # The old location is only a historical alias; build cwd uses the physical target.
        if source.exists():
            if source.resolve(strict=True) != target:
                raise ValueError('Historical source path points elsewhere')
        elif os.name == 'nt':
            subprocess.run([node, '-e', "require('fs').symlinkSync(process.argv[1],process.argv[2],'junction')", str(target), str(source)], check=True)
        else:
            source.symlink_to(target, target_is_directory=True)
        receipt = admin / 'migration-harness-source-location.json'
        if not receipt.exists():
            current = H['repo_snapshot'](str(target), manifest['artifact_root'])
            if {**current, 'root': state['before']['root']} != state['before']:
                raise ValueError('Source bytes, index, branch or HEAD changed during relocation')
            data = {'schema_version': 1, 'logical_root': state['before']['root'], 'physical_root': str(target),
                    'git_dir': str(admin), 'common_dir': str(common.resolve()),
                    'relocated_at': state['created_at'], 'before': state['before']}
            H['atomic_json_write'](receipt, {**data, 'sha256': H['canonical_sha256'](data)})
        after = H['repo_snapshot'](str(target), manifest['artifact_root'])
        if state['status'] != 'completed':
            if after != state['before'] or any(H['file_sha256'](run_dir / name) != digest for name, digest in state['ledgers'].items()):
                raise ValueError('Source or evidence changed; relocation remains blocked')
            operation = 'operator-relocate-' + H['canonical_sha256'](state['created_at'])[:16]
            if operation not in latest:
                H['append_journal_event'](run_dir, {'operation_id': operation, 'command': 'operator-relocate-worktree',
                                                  'status': 'committed', 'source': str(source), 'target': str(target),
                                                  'source_snapshot': after, 'location_receipt_sha256': H['file_sha256'](receipt)})
            state.update(status='completed', completed_at=H['utc_now']())
            H['atomic_json_write'](state_file, state)
        return state


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir', required=True)
    parser.add_argument('--target', required=True)
    parser.add_argument('--node', default='node')
    args = parser.parse_args()
    print(json.dumps(relocate(Path(args.run_dir), Path(args.target), args.node), ensure_ascii=False))
