"""Reproduce missed errors in ID-only validation, without altering any real output."""
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
import copy
from records import load,evidence,fill
from figure import render
from inspect_svg import audit,scope_check,constraints

root=Path(__file__).resolve().parents[1]/'fixtures'
spec=load(root/'demo_graph.json')
notes=[]
svg,geometry=render(spec,notes)
sources,content=evidence(root,spec,notes)
if notes:raise ValueError(notes)
def index(r):return {v.get('id'):v for v in r.iter() if v.get('id')}
def require(condition,item):
    if not condition:raise ValueError(item)
def test(folder):
    file=folder/'probe.svg'
    file.write_text(svg,encoding='utf8')
    def scan():
        return audit(file,spec,content,sources,geometry,claims=root/'demo_claims.json')['issues']
    require(not scan(),'clean example')
    for effect,expected in [('sign','terminal shape'),('arrow','points away'),('lane','region mismatch'),
                            ('legend','legend stroke'),('value','readout'),('endpoint','direction changed')]:
        doc=ET.fromstring(svg)
        items=index(doc)
        if effect=='sign':
            tip=items['edgegroup-e'].find(".//*[@class='edge-terminal']")
            tip[0].set('d','M-10 -4 L0 0 L-10 4 Z')
        elif effect=='arrow':
            tip=items['edgegroup-a'].find(".//*[@class='edge-terminal']")
            tip.set('transform',tip.get('transform').split('rotate')[0]+'rotate(-90)')
        elif effect=='lane':items['node-Fn'].set('data-compartment','CY')
        elif effect=='legend':items['key-rel-activation'][0].set('stroke','#B43429')
        elif effect=='value':items['value-G'].text='Low'
        else:items['edge-a'].set('data-to','L')
        require(set(items)==set(index(ET.fromstring(svg))),effect+' IDs')
        file.write_bytes(ET.tostring(doc))
        errors=scan()
        require(any(expected in v for v in errors),effect)
        print(effect,'IDs unchanged, detected:',errors[0])
    copy_spec=copy.deepcopy(spec)
    copy_spec['edges']=[e for e in copy_spec['edges'] if e['id']!='d']
    issues=[]
    new,_=render(copy_spec,issues)
    _,subset=evidence(root,copy_spec,issues)
    constraints(load(root/'demo_claims.json'),subset,index(ET.fromstring(new)),issues)
    require(any('claim 4:' in m for m in issues),'missing branch not flagged')
    doc=ET.fromstring(svg)
    index(doc)['text-R'].text='Unexpected'
    issues=[]
    scope_check(svg,doc,{'operations':[{'id':'text-B','text':'Regulator B'}]},issues)
    require(any('text-R' in m for m in issues),'out-of-scope editing')
    checks=[]
    sample={'case_id':'x','export_artifact':{'png':23}}
    schema={'output_contract':{'properties':{'export_artifact':{'type':'object','required':['pdf'],
                'properties':{'png':{'type':'string'}}}},'required':['case_id','extra']}}
    fill(sample,schema,{'contract_values':{'case_id':'wrong'}},checks)
    require(sample['case_id']=='x' and sample['status']=='partial' and len(checks)>=4,'schema check')
    print('Omitted branch, out-of-scope edit and incomplete contract detected.')
if __name__=='__main__':
    with TemporaryDirectory() as d:test(Path(d))
