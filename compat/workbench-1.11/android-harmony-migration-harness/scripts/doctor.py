#!/usr/bin/env python3
"""Check release, bundled skills, dependencies and optionally a configured project."""
import argparse,importlib.util,json,os,platform,shutil,sys,subprocess
from pathlib import Path
# Also allow runpy from the canonical maintenance tests.
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import ROOT,SKILLS,integrity,read,python_path,runtime_api,sha


def installed_engine(root, skills_dir=None):
    entry = Path(skills_dir or Path.home()/'.agents/skills')/'android-to-harmony-feature-rollout'
    scripts = entry/'scripts'
    marker = entry/'.harness-registration.json'
    if marker.is_file():
        scripts = Path(read(marker)['target'])/'scripts'
    expected = read(Path(root)/'release-capabilities.json')['quality_contract']['engine_files']
    if not scripts.is_dir():
        return {'status':'not_found','changes_performed':False}
    different = [name for name, wanted in expected.items() if not (scripts/name).is_file() or sha(scripts/name)!=wanted]
    return {'status':'different' if different else 'matches_package','different_modules':different,
            'changes_performed':False,'next':'Review version differences before installing; preserve original business receipts'}

def diagnose(root=ROOT,project=None):
    root=Path(root).resolve();issues=integrity(root)
    package_root=root
    dependencies={name:importlib.util.find_spec(name) is not None for name in ('PIL','numpy','skimage')}
    skills={name:(root/'skills'/name/'SKILL.md').is_file() for name in SKILLS}
    if platform.system() not in ('Darwin','Linux','Windows'):issues.append('core_runtime_unsupported_platform')
    if not ((3,9)<=sys.version_info[:2]<(3,13)):issues.append('tested_python_3_9_through_3_12_required')
    if not shutil.which('git'):issues.append('git_missing')
    for name,found in dependencies.items():
        if not found:issues.append('visual_dependency_missing:'+name)
    for name,found in skills.items():
        if not found:issues.append('bundled_skill_missing:'+name)
    project_issues=[];selected=None;toolchain=None;fxwiki_hint=None
    if project:
        config=root/'.local/projects.json'
        entries=read(config).get('projects',[]) if config.exists() else []
        selected=next((p for p in entries if p['id']==project),None)
        if not selected:project_issues.append('project_not_configured')
        else:
            for key in ('target_roots','source_roots'):
                if not selected.get(key) or not all(Path(v).is_dir() for v in selected[key]):project_issues.append(key+'_missing')
            build=Path(selected.get('build_cwd',''))
            for name in ('build-profile.json5','hvigorfile.ts'):
                if not (build/name).is_file():project_issues.append('build_file_missing:'+name)
            home=selected.get('deveco_home')
            toolchain=runtime_api(root)['deveco_layout'](home) if home else None
            if not toolchain:project_issues.append('deveco_node_or_hvigor_not_found')
            for root in selected.get('target_roots',[]):
                wiki=Path(root)/'fxwiki'/'android_wiki'/'index.md'
                if wiki.is_file():
                    fxwiki_hint=str(wiki.parent.parent.resolve())
                    break
            if not fxwiki_hint and selected.get('fxwiki_root'):
                custom=Path(selected['fxwiki_root'])
                if (custom/'android_wiki'/'index.md').is_file():fxwiki_hint=str(custom.resolve())
            if not fxwiki_hint:project_issues.append('fxwiki_not_found:expected harmony-root/fxwiki or fxwiki_root in projects.json')
    return {'status':'core_ready' if not issues else 'needs_setup','issues':issues,
        'release_integrity':'failed' if any(i.startswith('release_') for i in issues) else 'passed',
        'platform':platform.system(),'platform_validation':'Windows native adapted; macOS regression verified; native Windows acceptance pending',
        'python':sys.executable,'visual_dependencies':dependencies,'team_skills':skills,
        'project_status':('needs_setup' if project_issues else 'paths_ready') if project else 'not_checked',
        'project_issues':project_issues,'project':selected,'toolchain':toolchain,'fxwiki_root':fxwiki_hint,'device_accounts':'not_checked',
        'optional_tools':{name:shutil.which(name) for name in ('adb','hdc','rg','ffmpeg')},
        'installed_engine':installed_engine(package_root),
        'quality_gate_granted':False,'background_wakeup':False}

if __name__=='__main__':
    chosen=python_path()
    if Path(chosen).absolute()!=Path(sys.executable).absolute():raise SystemExit(subprocess.call([chosen,str(Path(__file__).resolve()),*sys.argv[1:]]))
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project');a=p.parse_args()
    try:
        result=diagnose(project=a.project);print(json.dumps(result,ensure_ascii=False,indent=2))
        raise SystemExit(0 if result['status']=='core_ready' and not result['project_issues'] else 2)
    except (ValueError,OSError) as exc:print(str(exc),file=sys.stderr);raise SystemExit(2)
