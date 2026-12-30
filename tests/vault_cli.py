"""Exercise real client originals in an isolated HOME with a fresh ephemeral passphrase."""
SETUP="""import secrets,sys
sys.path.insert(0,sys.argv[1])
import recorder as r
v=r.extension('vault_store')
phrase=secrets.token_hex(20)
v.create(r,phrase,approved=True,automatic=True)
print(phrase)
"""
# Keep the recovery key in the isolated parent test process, not on the command line.
VERIFY="""
v=r.extension('vault_store')
copies=v.entries(r)
assert sorted(c['agent'] for c in copies)==sorted(expected),([(c['agent'],c['manual']) for c in copies],list(expected))
for c in copies:
    data=v.restore(r,c['uid'],phrase)
    assert data['rows']==[['user',expected[c['agent']][0]],['assistant',expected[c['agent']][1]]]
    assert not data['manual']
    export=r.HOME.parent/(c['uid']+'.thbackup')
    v.export(r,c['uid'],export)
    assert v.recover(r,export,phrase)==data
"""
CHECK="""
import time
for _ in range(len(expected)):
    result=r.extension('vault_jobs').run_one(r,int(time.time())+180)
    assert result=='saved',result
"""+VERIFY
