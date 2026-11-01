"""Explicit, fresh private PostgreSQL16 cluster only. No DSN or external input."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

RUNTIME=Path('/home/aiops/scratch/bioplatform-master-execution-20261031/M06A-postgres-runtime-20261101')
LOCK=RUNTIME.parent/'HEAVY-VPS.lock'
REPO=Path(__file__).resolve().parents[2]


def main():
    if sys.argv[1:] != ['--execute-disposable-local'] or os.geteuid()==0:
        raise RuntimeError('explicit local execution as non-root required')
    for k in list(os.environ):
        if k.upper().startswith('PG'): del os.environ[k]
    import psycopg
    from tests.common import pg_attempt_ledger_cases as cases
    env={'PATH':'/usr/bin:/bin','LANG':'C','LC_ALL':'C'}
    def run(args):
        result=subprocess.run([str(a) for a in args],env=env,check=True,capture_output=True,text=True,timeout=25)
        return result.stdout
    init=RUNTIME/'wrappers/initdb';ctl=RUNTIME/'wrappers/pg_ctl'
    share=RUNTIME/'runtime/usr/share/postgresql/16'
    for p in (init,ctl,share/'postgres.bki'):
        if not p.is_file(): raise RuntimeError('existing runtime unavailable: '+str(p))
    if '16.' not in run([init,'--version']) or '16.' not in run([ctl,'--version']): raise RuntimeError('PG16 required')
    with LOCK.open('r+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        root=Path(tempfile.mkdtemp(prefix='attempt-pg-',dir='/home/aiops/scratch/correcoes-20261101/attempt-ledger-20261101'))
        sock=Path(tempfile.mkdtemp(prefix='attempt-socket-'));os.chmod(root,0o700);os.chmod(sock,0o700)
        data=root/'data';started=False;attempted=False;ambiguous=False
        handles={'root':str(root),'socket':str(sock),'start':'not_attempted','stop':'not_attempted'}
        def save(): (root/'handles.json').write_text(json.dumps(handles,indent=2)+'\n')
        def start():
            run([ctl,'-D',data,'-l',root/'postgres.log','-o',f'-k {sock} -h "" -p 55432','-w','start'])
        def stop(): run([ctl,'-D',data,'-m','fast','-w','stop'])
        def connect(connection_factory=psycopg.Connection):
            c=connection_factory.connect(host=str(sock),port=55432,dbname='postgres',user='postgres',autocommit=True,
                connect_timeout=3,options='-c timezone=UTC -c statement_timeout=7000 -c lock_timeout=5000 -c idle_in_transaction_session_timeout=10000')
            settings=c.execute("SELECT current_setting('data_directory'),inet_server_addr(),current_setting('fsync'),current_setting('synchronous_commit'),current_setting('listen_addresses'),current_setting('server_version_num')").fetchone()
            if settings[:5]!=(str(data),None,'on','on','') or not 160000<=int(settings[5])<170000:
                c.close();raise RuntimeError('private durable PG16 cluster not verified')
            handles['settings']={'data_directory':settings[0],'inet_server_addr':settings[1],
                'fsync':settings[2],'synchronous_commit':settings[3],'listen_addresses':settings[4],
                'server_version_num':settings[5],'timezone':c.execute('SHOW TimeZone').fetchone()[0],
                'psycopg':psycopg.__version__}
            save()
            return c
        def restart():
            nonlocal started,ambiguous
            ambiguous=True;handles['restart_stop']='attempted';save()
            stop();started=False;handles['restart_stop']='confirmed';save()
            handles['restart_start']='attempted';save()
            start();started=True;ambiguous=False;handles['restart_start']='confirmed';save()
        try:
            save();run([init,'-D',data,'-L',share,'-U','postgres','--auth-local=trust','--auth-host=reject','--no-locale','--encoding=UTF8'])
            attempted=True;handles['start']='attempted';save();start();started=True;handles['start']='confirmed';save()
            with connect() as c:
                c.execute((REPO/'deploy/migrations/integration/001_integration_events_effects.sql').read_text())
                c.execute((REPO/'deploy/migrations/integration/002_dispatch_attempt_ledger.sql').read_text())
            cases.CONNECT=connect;cases.RESTART=restart
            result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(cases))
            handles['tests_successful']=result.wasSuccessful();save()
            if not result.wasSuccessful(): raise RuntimeError('ledger tests failed')
        finally:
            if started and not ambiguous:
                handles['stop']='attempted';save()
                stop();handles['stop']='confirmed';save()
            elif attempted or ambiguous:
                handles['stop']='start_ambiguous_preserved';save()
            print(json.dumps(handles),flush=True)

if __name__=='__main__': main()
