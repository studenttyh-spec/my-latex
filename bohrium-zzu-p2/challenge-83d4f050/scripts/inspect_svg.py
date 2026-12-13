"""Read the saved SVG. Check evidence, source claims and visible geometry separately."""
from collections import defaultdict
from xml.etree import ElementTree as ET
import re, math, hashlib
from records import load, digest
from figure import STYLE
from layout import grow, segment, overlap

def norm(s):
    return ''.join(str(s).split())
def text(el):
    return ''.join(el.itertext()) if el is not None else ''
def refs(obj):
    r=obj.get('evidence') or []
    return [r] if isinstance(r,str) else r
def rect(e):
    x,y,w,h=[float(e.attrib[a]) for a in ('x','y','width','height')]
    return (x,y,x+w,y+h)
def tag(e):
    return e.tag.rsplit('}',1)[-1]
def near(a,b):
    return len(a)==len(b) and all(abs(x-y)<.12 for x,y in zip(a,b))
def nums(t):
    return list(map(float,re.findall(r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?',t)))
def on_border(pt,b):
    x,y=pt
    return b[0]-.1<=x<=b[2]+.1 and b[1]-.1<=y<=b[3]+.1 and min(abs(x-b[0]),abs(x-b[2]),abs(y-b[1]),abs(y-b[3]))<.12

# Independent signature of the visible terminal, not an inference from the edge class.
def symbol(group):
    if len(group)!=1:return 'invalid'
    el=group[0]
    if tag(el)=='circle' and near([float(el.get(k,0)) for k in ('cx','cy','r')],[-4,0,3.3]):return 'circle'
    d=el.get('d','')
    if tag(el)!='path':return 'invalid'
    return {'M-90L-50M-5-8L-58':'inhibit','M-10-4L00L-104Z':'arrow',
            'M-10-4L00L-104':'openarrow','M-120L-6-4L00L-64Z':'diamond'}.get(norm(d),'invalid')

def terminal_checks(group,rel,points,errors,key):
    kind,color,_=STYLE[rel]
    targets=[] if kind=='none' else [(points[-2],points[-1])]
    if kind=='circle':targets.append((points[1],points[0]))
    tips=[child for child in group if child.get('class')=='edge-terminal']
    observed=[symbol(t) for t in tips]
    if observed!=[kind]*len(targets):errors.append(key+': terminal shape/count mismatch')
    for t,(p,q) in zip(tips,targets):
        angle=math.degrees(math.atan2(q[1]-p[1],q[0]-p[0]))
        v=nums(t.get('transform',''))
        if len(v)!=3 or not near(v[:2],q) or abs((v[2]-angle+180)%360-180)>.15:
            errors.append(key+': terminal points away from its endpoint')
        channel='fill' if kind in ('arrow','diamond') else 'stroke'
        if len(t)!=1 or t[0].get(channel)!=color:errors.append(key+': terminal color mismatch')
    return observed

def native(ids,s,geom,issues):
    nodes,bands,observed,keys={},{},{},{}
    def check(ok,why):
        if not ok:issues.append(why)
    def visible(e,key):
        if e.get('transform') or e.get('display')=='none' or e.get('opacity')=='0' or e.get('visibility')=='hidden':
            issues.append(key+': unexpected transform or hidden object')
    for r in s.get('groups',[]):
        k=r['id']
        g=ids['group-'+k]
        visible(g,k)
        bands[k]=rect(g[0])
        check(norm(text(g))==norm(r['label']),k+': region label mismatch')
    for r in s['nodes']:
        k=r['id']
        el=ids['node-'+k]
        shape=ids['shape-'+k]
        visible(el,k)
        visible(shape,k)
        b=nodes[k]=rect(shape)
        lane=r.get('_lane',r.get('compartment')) or ''
        check(near(b,geom['node_bounds'][k]),k+': node moved')
        check(el.get('data-type')==r['type'] and el.get('data-compartment')==lane,k+': type/region mismatch')
        check(el.get('data-evidence')==str(r.get('evidence','')),k+': source mismatch')
        check(shape.get('fill')==r.get('_fill','#FFFFFF'),k+': color encoding mismatch')
        label=''.join(text(v) for v in el if v.get('id','').startswith('text-'))
        check(norm(label)==norm(r['label']),k+': entity label changed')
        check(norm(text(ids.get('value-'+k)))==norm(r.get('value_label','')),k+': readout mismatch')
        check(norm(text(ids.get('type-'+k)))==norm(r.get('tag',r['type'].replace('_',' ')).upper()),k+': type label changed')
        if lane:
            l,t,u,v=bands[lane]
            check(l<=b[0]+.1 and t<=b[1]+.1 and u+.1>=b[2] and v+.1>=b[3],k+': wrong compartment geometry')
        observed['node-'+k]=dict(label=label,region=lane,bounds=b,fill=shape.get('fill'))
    for r in s['edges']:
        k=r['id']
        rel=r['rel']
        group=ids.get('edgegroup-'+k)
        line=ids.get('edge-'+k)
        path=geom['connections'].get(k)
        if line is None or group is None or not path:
            issues.append(k+': relation missing from drawing');continue
        visible(group,k)
        visible(line,k)
        check(line in list(group) and group.get('data-edge')==k,k+': edge grouped incorrectly')
        check(line.get('data-from')==r['from'] and line.get('data-to')==r['to'] and
              'rel-'+rel in line.get('class','').split(),k+': relation or direction changed')
        check(line.get('data-evidence')==str(r.get('evidence','')),k+': source mismatch')
        check(line.get('stroke')==STYLE[rel][1] and abs(float(line.get('stroke-width',0))-float(r.get('_stroke',2.6)))<.001,k+': line encoding mismatch')
        dashed=bool(r.get('uncertain') or rel=='unknown')
        d=line.get('d','')
        values=nums(d)
        pts=list(zip(values[::2],values[1::2]))
        if dashed:
            from figure import dashes
            check(d==dashes(path) and 'M' in d,k+': tentative segments changed')
        else:
            check(len(pts)==len(path) and all(near(p,q) for p,q in zip(pts,path)) and d.count('M')==1,k+': rendered path changed')
            if len(pts)>=2:path=pts
        check(on_border(path[0],nodes[r['from']]) and on_border(path[-1],nodes[r['to']]),k+': source or target detached')
        for p,q in zip(path,path[1:]):
            for name,box in nodes.items():
                if overlap(segment(p,q),grow(box,-1)):issues.append(k+': path behind '+name)
        labels=''.join(text(el) for el in group if tag(el)=='text')
        check(norm(labels)==norm(r.get('label','')),k+': visible edge label mismatch')
        glyphs=terminal_checks(group,rel,path,issues,k)
        observed['edge-'+k]={'from':line.get('data-from'),'to':line.get('data-to'),'style':line.get('class'),
                             'terminals':glyphs,'stroke':line.get('stroke'),'label':labels,'dashed':dashed,
                             'start':path[0],'end':path[-1],'feedback':bool(r.get('feedback'))}
        keys[rel]=STYLE[rel][2]
        if dashed and rel!='unknown':keys['_dash']='tentative'
    for rel,label in keys.items():
        k='key-rel-'+rel
        key=ids[k]
        visible(key,k)
        target=s.get('legend_labels',{}).get(rel,label)
        check(norm(text(key))==norm(target),k+': legend description mismatch')
        kind='association' if rel=='_dash' else rel
        check(key[0].get('stroke')==STYLE[kind][1],k+': legend stroke mismatch')
        check((key[0].get('d','').count('M')>1)==(rel in ('_dash','unknown')),k+': legend dashes mismatch')
        x,y=nums(key[0].get('d',''))[:2]
        observed[k]=dict(label=text(key).strip(),terminals=terminal_checks(key,kind,[(x,y),(x+42,y)],issues,k))
    for enc in s.get('encodings',[]):
        k='key-encoding-'+enc['id']
        if k not in ids:
            issues.append(k+': unused or missing data key');continue
        key=ids[k]
        check(norm(text(key))==norm(enc['label']),k+': data label mismatch')
        if 'fill' in enc: check(key[0].get('fill')==enc['fill'],k+': fill mismatch')
        else:check(abs(float(key[0].get('stroke-width','0'))-float(enc['width']))<.001,k+': width mismatch')
    return observed

def constraints(claims,content,ids,issues):
    """Compare independently transcribed requirements, not generated expectations."""
    rows=[]
    for i,c in enumerate(claims,1):
        section=c.get('section','edges')
        fields=c['match']
        if not fields or section not in ('nodes','edges','groups','elements','encodings'):
            raise ValueError('check claim section and fields for '+str(i))
        matches=[]
        for r in content.get(section,[]):
            if r['svg_id'] not in ids:continue
            if not all(r.get(k)==v for k,v in fields.items()):continue
            if not set(refs(c)).issubset(refs(r)):continue
            matches.append(r['svg_id'])
        forbidden=bool(c.get('forbid'))
        ok=not matches if forbidden else bool(matches)
        if not ok:issues.append('claim '+str(i)+': '+('forbidden item shown' if forbidden else 'required item missing or unsupported'))
        if not c.get('basis'):issues.append('claim '+str(i)+': add workorder or source locator')
        rows.append(dict(index=i,check=c,matches=matches,ok=ok))
    return rows

def scope_check(before,after,edit,issues):
    """Check the surviving XML independently. Covers untouched anonymous descendants."""
    old=ET.fromstring(before)
    wanted={};removed=set()
    for op in edit.get('operations',[]):
        k=op.get('id')
        if op.get('remove'):
            removed.add('edgegroup-'+k[5:] if k in edit.get('components_removed',[]) else k)
        if 'text' in op:wanted[k,'text']=str(op['text'])
        for name,value in op.get('attrs',{}).items():wanted[k,'@'+name]=str(value)
    matched=set()
    visited=0
    def walk(a,b,path):
        nonlocal visited
        visited+=1
        k=a.get('id')
        if a.tag!=b.tag or k!=b.get('id'):
            issues.append('structure changed at '+path);return
        for attr in a.attrib.keys()|b.attrib.keys():
            token=(k,'@'+attr)
            if token in wanted:matched.add(token)
            if wanted.get(token,a.get(attr))!=b.get(attr):issues.append('attribute drift '+path+' @'+attr)
        if (k,'text') in wanted:
            matched.add((k,'text'))
            if text(b)!=wanted[k,'text']:issues.append('text mismatch '+k)
            return
        if tag(a)=='metadata' and edit.get('components_removed'):
            import json
            meta=json.loads(text(a))
            meta['edge_ids']=[i for i in meta['edge_ids'] if 'edge-'+i not in edit['components_removed']]
            if json.loads(text(b))!=meta:issues.append('unexpected metadata change')
            return
        if a.text!=b.text and (a.text or '').strip()!=(b.text or '').strip():issues.append('text drift '+path)
        left=[c for c in a if c.get('id') not in removed]
        if len(left)!=len(b):
            issues.append('child count changed '+path);return
        for i,(p,q) in enumerate(zip(left,b)):
            where=path+'/'+(p.get('id') or str(i))
            if (p.tail or '').strip()!=(q.tail or '').strip():issues.append('tail changed '+where)
            walk(p,q,where)
    walk(old,after,'root')
    for k,field in wanted.keys()-matched:issues.append('missing edit target '+str(k)+' '+field)
    if removed.intersection(e.get('id') for e in after.iter()):issues.append('requested removal still present')
    return dict(compared_elements=visited,requested_changes=len(wanted),found_targets=len(matched),
                checked_removals=sorted(removed),scope='Text content, structure, direct attributes and named removals. Inspect CSS and layout visually.')

def audit(target,s,content,sources,geom=None,original=None,edit=None,claims=None):
    root=ET.parse(target).getroot()
    ids={e.get('id'):e for e in root.iter() if e.get('id')}
    problems=[]
    by_source=defaultdict(list)
    index={}
    for section in ('nodes','edges','groups','encodings','elements'):
        for obj in content.get(section,[]):
            key=obj['svg_id']
            if section=='encodings' and geom:key='key-encoding-'+obj['id']
            el=ids.get(key)
            if el is None:problems.append('missing '+key)
            index[key]={'section':section,'references':refs(obj),'found':el is not None}
            for r in refs(obj):by_source[r].append(key)
            if el is None or section!='elements':continue
            desired=obj.get('text',obj.get('label') if tag(el) in ('text','tspan') else None)
            if desired is not None and norm(text(el))!=norm(desired):problems.append(key+': edited text not as specified')
            for k,v in obj.get('attrs',{}).items():
                if el.get(k)!=str(v):problems.append(key+': expected attribute '+k)
            index[key]['readback']=dict(text=text(el)[:512],tag=tag(el),attrs={k:el.get(k) for k in obj.get('attrs',{})})
    result=dict(svg_sha256=digest(target),by_element=index,by_source=by_source,
                sources={r['id']:r for r in sources},issues=problems,
                scope='Native drawing symbols and coordinates' if geom else 'External file: declared IDs, text, direct attributes and edit boundaries')
    if geom:
        try:result['observed']=native(ids,s,geom,problems)
        except (KeyError,ValueError,TypeError,IndexError) as e:problems.append('missing or malformed SVG component: '+str(e))
    if edit is not None and original is not None:
        result['edit_scope']=scope_check(original,root,edit,problems)
    if claims is not None:
        result['requirements']=constraints(load(claims),content,ids,problems)
        result['requirements_sha256']=digest(claims)
    result['status']='partial' if problems else 'ok'
    return result
