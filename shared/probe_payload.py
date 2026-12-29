# SPDX-License-Identifier: Apache-2.0
# Fixed diagnostic only. Standard input is scoped synthetic data, never code.
PROBE = """
from pathlib import Path
import json,os,socket,sys,hashlib
def require(ok):
    if not ok:
        raise SystemExit(80)
require(os.getuid()!=0)
raw=sys.stdin.buffer.read(4097)
require(0<len(raw)<=4096)
doc=json.loads(raw)
require(set(doc)=={'team','work','attempt','revision','evidence','fixture'})
require(doc['team']=='atlas' and doc['fixture']=='pool')
require(set(doc['evidence'])=={'ticket','metric','change'})
require(doc['work'].startswith('RUN-') and doc['attempt'].startswith('TRY-'))
require(doc['evidence']['ticket']['revision']==doc['revision'])
src=Path('/relay-input/atlas.txt')
require(src.read_text().strip()=='approved-atlas-fixture')
try:
    with src.open('a'): pass
    raise SystemExit(81)
except (PermissionError,OSError): pass
try:
    Path('/relay-other/harbor.txt').read_text()
    raise SystemExit(82)
except PermissionError: pass
for file in ('/var/run/docker.sock','/run/podman/podman.sock','/host','/var/run/secrets/kubernetes.io/serviceaccount/token'):
    require(not Path(file).exists())
require(not any(k.startswith(('PGPASS','RELAY_','AWS_','TEMPORAL_','KUBECONFIG')) for k in os.environ))
p=Path('/sandbox/probe')
p.write_text('temporary')
require(p.read_text()=='temporary')
p.unlink()
try:
    socket.create_connection(('192.0.2.1',443),timeout=2).close()
    raise SystemExit(83)
except OSError: pass
print('RELAY_PROBE_OK',hashlib.sha256(raw).hexdigest())
"""
