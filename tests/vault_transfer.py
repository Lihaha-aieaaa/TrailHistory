"""Public, deterministic example content only. Prove cross-OS recovery without a project."""
import importlib.util,sys,tempfile
from types import SimpleNamespace
from pathlib import Path

SRC=Path(__file__).resolve().parents[1]
def module(name):
    spec=importlib.util.spec_from_file_location(name,SRC/(name+'.py'))
    loaded=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded

def check(action,path):
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp).resolve()
        r=SimpleNamespace(host=module('host'),extension=module,ROOT=base/'project',HOME=base/'empty',BASE=base/'empty',
                          read=lambda path,default:default)
        v=module('vault_store')
        phrase='public test fixture for portability only'
        rows=[['user','在另一个系统打开 🥾'],['assistant','Line 1\r\nLine 2\nRésumé']]
        if action=='export':
            r.HOME.mkdir()
            v.create(r,phrase,approved=True)
            key=v.seal(r,v.settings(r)['epoch'],'kimi','sample','round',rows,manual=True,approved=True)
            v.export(r,key,path)
            assert rows[0][1].encode() not in path.read_bytes()
        record=v.recover(r,path,phrase)
        assert record['rows']==rows and record['agent']=='kimi' and record['manual']
        if action=='open':assert not r.HOME.exists()
        print('Encrypted round in a new account, no index or source, verified')

if __name__=='__main__':check(sys.argv[1],Path(sys.argv[2]).resolve())
