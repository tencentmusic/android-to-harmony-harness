#!/usr/bin/env python3
"""Offline portability checks in temporary directories, without business code or devices."""
import argparse,json,os,runpy,subprocess,sys,tempfile,time
from pathlib import Path
from common import ROOT,python_path,integrity,runtime_api,write


def selftest(root=ROOT):
    root=Path(root).resolve();runtime=runtime_api(root);checks=[]
    def check(name,fn):
        try:
            fn();checks.append({'check':name,'status':'passed'})
        except Exception as exc:
            checks.append({'check':name,'status':'failed','detail':str(exc)})
    def require(value,message):
        if not value:raise AssertionError(message)
    def cli(*args):
        p=subprocess.run([sys.executable,str(root/'scripts/harness.py'),*map(str,args)],
                         capture_output=True,encoding='utf-8',timeout=20)
        return p,json.loads(p.stdout) if p.stdout.strip() else {}
    check('release_integrity',lambda:require(not integrity(root),'Release bytes differ'))
    with tempfile.TemporaryDirectory(prefix='harness-selftest-') as directory:
        work=Path(directory)/'中文 space & literal';work.mkdir()
        core=root/'skills/android-to-harmony-feature-rollout/scripts/harness_runtime.py'
        def unicode_state():
            p=work/'状态.json';value={'原因':'中文，原始字节','path':str(work)}
            runtime['write_json'](p,value)
            require(runtime['load'](p)==value,'Unicode state changed')
        check('utf8_state_and_paths',unicode_state)
        def capabilities():
            p,value=cli('capabilities')
            require(p.returncode==0,p.stderr)
            require(len(value['commands'])==26 and len(value['phases'])==12,'Public contract changed')
        check('portable_cli',capabilities)
        def locks():
            lock=work/'mutex'
            script=('import runpy,sys; from pathlib import Path; r=runpy.run_path(sys.argv[1]); '
                    'cm=r["file_lock"](Path(sys.argv[2]),shared=True,timeout=.1); '
                    'v=cm.__enter__(); print("acquired" if v else "busy",flush=True); cm.__exit__(None,None,None)')
            def attempt():
                return subprocess.check_output([sys.executable,'-c',script,str(core),str(lock)],encoding='utf-8',timeout=5).strip()
            with runtime['file_lock'](lock) as got:
                require(got,'Could not lock a new file');require(attempt()=='busy','Reader bypassed writer')
            require(attempt()=='acquired','Lock did not release')
        check('cross_process_lock_contention_and_release',locks)
        def python_adapter():
            script=work/'adapter.py';script.write_text('print("candidate")\n',encoding='utf-8')
            if os.name!='nt':
                script.write_text('#!'+sys.executable+'\n'+script.read_text(encoding='utf-8'),encoding='utf-8');script.chmod(0o755)
            result=runtime['run_process']([str(script)],cwd=work,log_path=work/'adapter.log',progress_path=work/'adapter.json',timeout_seconds=5,idle_timeout_seconds=5)
            require(result['exit_code']==0,'Python adapter failed')
        check('python_adapter_entry',python_adapter)
        def timeout_tree():
            marker=work/'leaked-child'
            child=f'import time; from pathlib import Path; time.sleep(2); Path({str(marker)!r}).write_text("leaked")'
            parent=f'import subprocess,sys,time; subprocess.Popen([sys.executable,"-c",{child!r}]); print("started",flush=True); time.sleep(15)'
            result=runtime['run_process']([sys.executable,'-u','-c',parent],cwd=work,
                 log_path=work/'timeout.log',progress_path=work/'timeout.json',timeout_seconds=.8,idle_timeout_seconds=10)
            time.sleep(2.2)
            require(result['status']=='timed_out' and result['exit_code']==124,'Timeout reported success')
            require(not marker.exists(),'Child survived cancellation')
        check('bounded_timeout_and_child_cleanup',timeout_tree)
        def dossier():
            for workflow in ('legacy_migration','feature_delivery'):
                case=work/workflow;case.mkdir();android=case/'android';harmony=case/'harmony'
                for repo in (android,harmony):
                    repo.mkdir()
                    (repo/'entry.txt').write_text('fixture\n',encoding='utf-8')
                    for args in [('init','-q'),('config','user.email','selftest@example.invalid'),('config','user.name','Harness Selftest'),('add','.'),('commit','-q','-m','fixture')]:
                        subprocess.run(['git','-C',str(repo),*args],capture_output=True,check=True,timeout=10)
                run=harmony/'docs/migration-cases/selftest/harness'
                profile=case/'profile.md';profile.write_text('# Synthetic selftest profile\n',encoding='utf-8')
                p,_=cli('start','--run-dir',run,'--feature-id','selftest','--goal','离线跨平台检查',
                    '--mode','analysis','--workflow',workflow,'--profile',profile,
                    '--android-root',android,'--harmony-root',harmony,'--comparison-base','HEAD',
                    '--android-entry',android/'entry.txt','--harmony-target',harmony/'entry.txt')
                require(p.returncode==0,p.stderr)
                before={p.name:p.read_bytes() for p in run.glob('*.json')}
                p,paused=cli('runtime','--run-dir',run,'--action','pause','--reason','中文暂停')
                require(p.returncode==0,p.stderr)
                p,resumed=cli('resume','--run-dir',run,'--json');require(p.returncode in (0,2),p.stderr)
                p,verified=cli('verify','--run-dir',run,'--minimum','delivery_ready','--json')
                require(p.returncode==2 and not verified.get('verified'),'Incomplete fixture was promoted to delivery')
                require(before=={p.name:p.read_bytes() for p in run.glob('*.json')},'Read commands changed core ledgers')
        check('both_workflows_start_pause_resume_and_block_incomplete_delivery',dossier)
    return {'status':'passed' if all(c['status']=='passed' for c in checks) else 'failed',
        'platform':__import__('platform').platform(),'python':sys.version,'checks':checks,
        'scope':'offline synthetic portability; no real DevEco build, browser, device, business acceptance or optional HomeTrans validation',
        'quality_gate_granted':False}


if __name__=='__main__':
    chosen=python_path()
    if Path(chosen).absolute()!=Path(sys.executable).absolute():
        raise SystemExit(subprocess.call([chosen,str(Path(__file__).resolve()),*sys.argv[1:]]))
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output');a=p.parse_args()
    result=selftest()
    if a.output:write(Path(a.output),result)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    raise SystemExit(0 if result['status']=='passed' else 2)
