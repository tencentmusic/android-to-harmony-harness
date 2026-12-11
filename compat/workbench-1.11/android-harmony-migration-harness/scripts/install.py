#!/usr/bin/env python3
"""Install all three skills together; preserve conflicts unless --replace is explicit."""
import argparse,json,os,shutil,sys,tempfile,uuid
from pathlib import Path
from common import ROOT,SKILLS,release_version,integrity,read,write,sha
from bootstrap import setup


def registration_matches(entry,target):
    if entry.is_symlink():return entry.resolve()==target.resolve()
    marker=entry/'.harness-registration.json'
    if not marker.is_file() or marker.is_symlink():return False
    try:
        receipt=read(marker)
        return (receipt.get('target')==str(target.resolve()) and
                receipt.get('entry_sha256')==sha(entry/'SKILL.md') and
                receipt.get('source_sha256')==sha(target/'SKILL.md') and
                {p.name for p in entry.iterdir()}=={'SKILL.md','.harness-registration.json'})
    except (OSError,ValueError,TypeError):return False


def create_registration(entry,target,mode):
    if mode=='symlink':
        entry.symlink_to(target,target_is_directory=True)
        return
    content=(target/'SKILL.md').read_text(encoding='utf-8')
    if not content.startswith('---\n') or '\n---' not in content[4:]:
        raise ValueError('Bundled skill has no frontmatter')
    end=content.index('\n---',4)+4
    pointer=(content[:end]+'\n\n这是已安装团队包的转发入口。执行前必须读取唯一技能正文：\n\n'
             +str(target.resolve()/'SKILL.md')+'\n\n其中的相对引用以该正文目录为基准。'
             '核心、其他技能和资源均使用原团队包；此入口不保存引擎副本。\n')
    prepared=Path(tempfile.mkdtemp(prefix='.harness-register-',dir=entry.parent))
    try:
        (prepared/'SKILL.md').write_text(pointer,encoding='utf-8')
        write(prepared/'.harness-registration.json',{'target':str(target.resolve()),
              'source_sha256':sha(target/'SKILL.md'),'entry_sha256':sha(prepared/'SKILL.md')})
        prepared.rename(entry)
    finally:
        if prepared.exists():shutil.rmtree(prepared)


def remove_registration(entry,target):
    if entry.is_symlink() and entry.resolve()==target.resolve():entry.unlink()
    elif registration_matches(entry,target):shutil.rmtree(entry)


def install(source=ROOT,install_dir=None,skills_dir=None,replace=False,skip_deps=False,wheelhouse=None,legacy_skills_dir=None,register_only=False,registration=None):
    source=Path(source).resolve()
    if integrity(source):raise ValueError('Release integrity failed; no installation was performed')
    version=release_version(source)
    if register_only and install_dir:
        raise ValueError('register-only keeps the extracted location; omit install-dir')
    destination=source if register_only else Path(install_dir or Path.home()/'.local/share/migration-harness-team'/version).expanduser().absolute()
    registration=registration or ('pointer' if os.name=='nt' else 'symlink')
    if registration not in ('pointer','symlink'):raise ValueError('Unknown registration mode')
    skills=Path(skills_dir or Path.home()/'.agents/skills').expanduser().absolute()
    for p in (destination,skills):
        if p in (Path(p.anchor),Path.home()):raise ValueError('Use a dedicated install/skills directory')
    if destination==skills or destination in skills.parents or skills in destination.parents:
        raise ValueError('Release and skill discovery directories must be separate')
    legacy=Path(legacy_skills_dir).expanduser().absolute() if legacy_skills_dir else (Path.home()/'.codex/skills' if skills_dir is None else None)
    legacy_conflicts=[legacy/name for name in SKILLS if legacy is not None and (legacy/name/'SKILL.md').is_file()
                      and (legacy/name).resolve()!=(destination/'skills'/name).resolve()]
    # Inspect every conflict before writing any registration.
    conflicts=[]
    for name in SKILLS:
        entry=skills/name;target=destination/'skills'/name
        if registration_matches(entry,target):continue
        if entry.exists() or entry.is_symlink():conflicts.append(entry)
    conflicts.extend(legacy_conflicts)
    if conflicts and not replace:
        raise ValueError('Existing skills preserved; review and use --replace to back up and replace: '+', '.join(map(str,conflicts)))
    if destination.exists() or destination.is_symlink():
        if destination.is_symlink() or not destination.is_dir() or integrity(destination):
            raise ValueError('Install destination exists but is not this intact managed release; choose a new install-dir')
        if sha(destination/'release-files.json')!=sha(source/'release-files.json'):
            raise ValueError('Different release at destination; choose a new install-dir')
    else:
        destination.parent.mkdir(parents=True,exist_ok=True)
        prepared=Path(tempfile.mkdtemp(prefix='.prepare-harness-',dir=destination.parent))
        for relative in read(source/'release-files.json'):
            target=prepared/relative;target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(source/relative,target)
        shutil.copy2(source/'release-files.json',prepared/'release-files.json')
        if integrity(prepared):raise ValueError('Prepared copy changed; retained for inspection: '+str(prepared))
        prepared.rename(destination)
    # Dependencies complete before registrations change. A failed setup is resumable.
    if not skip_deps:setup(destination,wheelhouse)
    skills.mkdir(parents=True,exist_ok=True)
    backup=destination.parent/'backups'/uuid.uuid4().hex
    changes=[]
    try:
        for entry in legacy_conflicts:
            saved=backup/'legacy'/entry.name;saved.parent.mkdir(parents=True,exist_ok=True)
            entry.rename(saved);changes.append((entry,saved))
        for name in SKILLS:
            entry=skills/name;target=destination/'skills'/name
            if registration_matches(entry,target):continue
            prior=None
            if entry.exists() or entry.is_symlink():
                if not replace:raise ValueError('Skill appeared during install; refusing overwrite')
                prior=backup/'modern'/name;prior.parent.mkdir(parents=True,exist_ok=True);entry.rename(prior)
            changes.append((entry,prior))
            create_registration(entry,target,registration)
    except BaseException:
        for entry,prior in reversed(changes):
            remove_registration(entry,destination/'skills'/entry.name)
            if prior is not None and not entry.exists() and not entry.is_symlink():prior.rename(entry)
        raise
    result={'status':'registered' if register_only else 'installed','registration':registration,'version':version,'installation':str(destination),'skills_dir':str(skills),
            'skills':list(SKILLS),'dependencies':'not_checked' if skip_deps else 'ready',
            'backups':str(backup) if backup.exists() else None,'next':'Open a new Codex task, then configure a real project'}
    previous=destination/'.local/install-receipt.json'
    if previous.exists():
        history=destination/'.local/install-history'/str(uuid.uuid4());history.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(previous,history)
    write(previous,result)
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--register-only',action='store_true',help='Register the extracted package without copying it')
    p.add_argument('--registration',choices=['pointer','symlink'],help='Default: pointer on Windows, symlink on POSIX')
    p.add_argument('--install-dir');p.add_argument('--skills-dir');p.add_argument('--replace',action='store_true')
    p.add_argument('--skip-deps',action='store_true',help='Use an already managed Python environment; doctor still validates it')
    p.add_argument('--legacy-skills-dir',help='Override the legacy skill root when testing or using a custom installation')
    p.add_argument('--wheelhouse',help='Optional predownloaded wheels for offline dependency setup')
    a=p.parse_args()
    try:print(json.dumps(install(install_dir=a.install_dir,skills_dir=a.skills_dir,replace=a.replace,skip_deps=a.skip_deps,wheelhouse=a.wheelhouse,legacy_skills_dir=a.legacy_skills_dir,register_only=a.register_only,registration=a.registration),ensure_ascii=False,indent=2))
    except (ValueError,OSError) as exc:print(str(exc),file=sys.stderr);raise SystemExit(2)
