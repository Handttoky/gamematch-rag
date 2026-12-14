"""Run a fresh interpreter where AI imports are unavailable, not just unset keys."""
import subprocess
import sys
from pathlib import Path


def test_sample_and_status_start_without_ai_packages_or_env(tmp_path):
    root=Path(__file__).resolve().parents[1]
    code=r'''
import builtins, importlib.util, os
os.environ['GAMEMATCH_DATA_ROOT']=os.environ['QA_DATA_ROOT']
for key in ('OPENAI_API_KEY','CHAT_MODEL','EMBEDDING_MODEL'):os.environ.pop(key,None)
blocked={'openai','langchain_openai','langchain_text_splitters','langgraph','chromadb','requests'}
real_import=builtins.__import__
real_spec=importlib.util.find_spec
def no_ai(name,globals=None,locals=None,fromlist=(),level=0):
    if level==0 and name.split('.')[0] in blocked:raise ModuleNotFoundError(name)
    return real_import(name,globals,locals,fromlist,level)
builtins.__import__=no_ai
importlib.util.find_spec=lambda name,*a,**k: None if name.split('.')[0] in blocked else real_spec(name,*a,**k)
from server import app
from fastapi.testclient import TestClient
with TestClient(app) as c:
    b=c.get('/api/bootstrap')
    assert b.status_code==200 and not b.json()['ai_configured']
    assert len(b.json()['themes'])==8
    assert c.post('/api/matches',json={'themes':['cozy']}).status_code==200
from src import cli
import sys
sys.argv=['cli','status'];cli.main()
print('minimal startup passed')
'''
    import os
    env={**os.environ,'QA_DATA_ROOT':str(tmp_path)}
    result=subprocess.run([sys.executable,'-c',code],cwd=root,env=env,capture_output=True,text=True,timeout=25)
    assert result.returncode==0,result.stderr
    assert 'minimal startup passed' in result.stdout
