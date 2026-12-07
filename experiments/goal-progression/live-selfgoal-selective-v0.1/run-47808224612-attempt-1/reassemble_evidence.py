#!/usr/bin/env python3
"""Restore the byte-exact saved ZIP; no API calls or third-party dependencies."""
import argparse, hashlib, json, os, tempfile, zipfile
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--manifest',type=Path,required=True)
p.add_argument('--output',type=Path,required=True)
a=p.parse_args()
m=json.loads(a.manifest.read_text())
assert m['format']=='hiergoal-binary-archive-v1'
assert not a.output.exists(), 'Refusing to overwrite output'
a.output.parent.mkdir(parents=True,exist_ok=True)
h=hashlib.sha256(); total=0
fd,tmp=tempfile.mkstemp(prefix='restore-',suffix='.partial',dir=a.output.parent)
try:
 with os.fdopen(fd,'wb') as out:
  names=set()
  for part in m['parts']:
   name=part['name']
   assert Path(name).name==name and '/' not in name and '\\' not in name and name not in names
   names.add(name); src=a.manifest.parent/name
   assert src.is_file() and not src.is_symlink()
   ph=hashlib.sha256(); size=0
   with src.open('rb') as inp:
    for b in iter(lambda:inp.read(2*1024*1024),b''):
     ph.update(b);h.update(b);size+=len(b);total+=len(b);out.write(b)
   assert size==part['bytes'] and ph.hexdigest()==part['sha256'], 'Part mismatch'
 assert total==m['bytes'] and h.hexdigest()==m['sha256'], 'Whole ZIP mismatch'
 with zipfile.ZipFile(tmp) as z:assert z.testzip() is None, 'ZIP CRC mismatch'
 os.link(tmp,a.output)
 print(json.dumps({'bytes':total,'sha256':h.hexdigest(),'zip_crc':'PASS','output':str(a.output)}))
finally:
 Path(tmp).unlink(missing_ok=True)
