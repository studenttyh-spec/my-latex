"""Reproducible synthetic example only. Writes to a caller-owned directory."""
from pathlib import Path
import argparse, subprocess, sys, shutil, json
from xml.etree import ElementTree as ET
from records import load, save

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--dpi',type=int,default=192)
    a=ap.parse_args()
    base=a.out.resolve()
    src=base/'input'
    src.mkdir(parents=True,exist_ok=True)
    here=Path(__file__).resolve().parent
    fixture=here.parent/'fixtures'
    shutil.copyfile(fixture/'source.txt',src/'source.txt')
    fields='case_id status editable_source export_artifact content_map compliance_checks exceptions'.split()
    save(src/'case.json',{'case_id':'SYNTHETIC-EXAMPLE','output_contract':fields})
    (src/'task.md').write_text('Illustrate the supplied synthetic text. Include every supported relation and its scope.',encoding='utf8')
    args=[sys.executable,'-B',str(here/'run_case.py'),'--input',str(src),'--spec',str(fixture/'demo_graph.json'),
          '--output',str(base/'out'),'--work',str(base/'work'),'--dpi',str(a.dpi),
          '--claims',str(fixture/'demo_claims.json')]
    proc=subprocess.run(args)
    r=load(base/'out'/'result.json')
    if proc.returncode: raise SystemExit('See result.json partial_notes for specific issues.')
    assert all(k in r and r[k] is not None for k in fields)
    assert len(r['sources'])==6 and all(c['check'].startswith('anchor match') for c in r['sources'])
    root=ET.parse(r['editable_source']).getroot()
    ids={el.get('id') for el in root.iter()}
    assert all('edge-'+e['id'] in ids for e in r['content_map']['edges'])
    assert len(r['content_map']['nodes'])==7 and len(r['content_map']['edges'])==8
    assert r['compliance_checks']['edit_probe']['verified']
    proof=load(base/'out'/'semantic-audit.json')
    assert len(proof['requirements'])==8 and not proof['issues']
    assert proof['observed']['edge-e']['terminals']==['inhibit']
    assert proof['observed']['edge-b']['terminals']==['circle','circle']
    assert set(proof['by_source']['S6'])=={'node-G','key-encoding-up'}
    print('Synthetic example verified. Inspect the files in',base/'out')

if __name__=='__main__': main()
