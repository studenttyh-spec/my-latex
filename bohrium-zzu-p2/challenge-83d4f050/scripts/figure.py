"""Editable, source-indexed pathway drawing. No inference of biology."""
from collections import Counter
from xml.etree import ElementTree as ET
import re, json
from math import ceil
from drawkit import esc, _terminal, est_width, wrap_text, VERSION
from layout import center, plan, connectors

# The same code paints both key and data. Feedback is topology, not sign.
STYLE={
 'activation':('arrow','#00785F','activation'),
 'inhibition':('inhibit','#B43429','inhibition'),
 'transport':('openarrow','#6240AA','transport'),
 'modification':('diamond','#965700','modification'),
 'binding':('circle','#925627','binding'),
 'association':('none','#556B78','association'),
 'causal':('arrow','#205FA5','causal effect'),
 'sequence':('openarrow','#324A5F','sequence'),
 'unknown':('none','#64748B','direction unresolved')}
INK='#152E41'
def box(b,fill,border='none',width=1,rx=6,extra=''):
    x,y,X,Y=b
    return f'<rect x="{x:g}" y="{y:g}" width="{X-x:g}" height="{Y-y:g}" rx="{rx}" fill="{fill}" stroke="{border}" stroke-width="{width}" {extra}/>'
def txt(x,y,value,size=14,color=INK,weight=400,anchor='start',eid=''):
    idpart=' id="'+esc(eid)+'"' if eid else ''
    return f'<text{idpart} x="{x:g}" y="{y:g}" font-size="{size:g}" font-weight="{weight}" text-anchor="{anchor}" fill="{color}">{esc(value)}</text>'
def dashes(points):
    # Explicit geometry survives renderers that discard stroke-dasharray.
    commands=[]
    for (x,y),(X,Y) in zip(points,points[1:]):
        length=max(abs(X-x),abs(Y-y))
        if not length: continue
        for i in range(0,int(length+.999),12):
            t,u=i/length,min(1,(i+7)/length)
            commands.append(f'M{x+(X-x)*t:g} {y+(Y-y)*t:g} L{x+(X-x)*u:g} {y+(Y-y)*u:g}')
    return ' '.join(commands)
def glyph(e,points,eid=''):
    rel=e['rel']
    kind,color,_=STYLE[rel]
    d='M '+' L '.join(f'{x:g} {y:g}' for x,y in points)
    actual=dashes(points) if e.get('uncertain') or rel=='unknown' else d
    w=float(e.get('_stroke',2.6))
    attr=f' id="edge-{eid}" data-from="{esc(e["from"])}" data-to="{esc(e["to"])}" data-evidence="{esc(e.get("evidence",""))}"' if eid else ''
    output=f'<path{attr} class="edge rel-{rel}" d="{actual}" stroke="{color}" fill="none" stroke-width="{w:g}" stroke-linejoin="round"/>'
    output+=_terminal(kind,color,d)
    if kind=='circle':
        output+=_terminal(kind,color,'M %g %g L %g %g'%(*points[1],*points[0]))
    return output
def palette(s):
    styles={}
    for k in s.get('encodings',[]):
        key=k['id']
        if key in styles: raise ValueError('duplicate encoding '+key)
        if not k.get('label') or not k.get('evidence'): raise ValueError('encoding needs label & evidence '+key)
        if 'fill' in k and not re.fullmatch(r'#[a-fA-F0-9]{6}',k['fill']): raise ValueError('expected hex fill')
        if ('fill' in k)==('width' in k): raise ValueError('choose one node fill or edge width per encoding')
        styles[key]=k
    used=[]
    for rows,attr in ((s['nodes'],'fill'),(s['edges'],'width')):
        for n in rows:
            if n.get('encoding'):
                k=styles[n['encoding']]
                if attr not in k: raise ValueError('mismatched encoding '+k['id'])
                n['_fill' if attr=='fill' else '_stroke']=k[attr]
                if attr=='width' and not 1<=float(k[attr])<=5: raise ValueError('edge width 1–5')
                used.append(k['id'])
    return [v for k,v in styles.items() if k in used]
def render(s,notes):
    nodes,edges=s['nodes'],s.get('edges',[])
    layers=s.get('groups',[])
    if not nodes: raise ValueError('no supported entities')
    for rows in (nodes,edges,layers):
        ids=[n['id'] for n in rows]
        if len(set(ids))!=len(ids) or not all(re.fullmatch('[A-Za-z0-9_.-]+',i) for i in ids):
            raise ValueError('use unique simple ids within each layer')
    idx={n['id']:n for n in nodes}
    for g in layers:
        if set(g.get('nodes',[]))-idx.keys(): raise ValueError(g['id']+': missing member')
    for n in nodes:
        if not n.get('type') or not n.get('label'): raise ValueError('entity requires type & label')
    for e in edges:
        if e.get('from') not in idx or e.get('to') not in idx or e.get('rel') not in STYLE:
            raise ValueError('unresolved endpoint or relation '+e['id'])
        a,b=idx[e['from']],idx[e['to']]
        if e['rel']=='transport' and a.get('identity') and b.get('identity') and a['identity']!=b['identity']:
            notes.append(e['id']+': transported identities disagree')
        if e.get('uncertain') and not (s.get('uncertainty') or e.get('reason')):
            notes.append(e['id']+': explain the tentative relation')
        if e['rel']=='unknown': notes.append(e['id']+': direction unresolved')
        if e['rel']=='modification' and not e.get('label'): notes.append(e['id']+': specify modification if known')
    colors=palette(s)
    W,H,boxes,tags=plan(s,notes)
    for e in edges:
        if e['rel']!='transport': continue
        a,b=(idx[e[k]] for k in ('from','to'))
        if not (a.get('identity') and b.get('identity')) and (a['label']!=b['label'] or a['type']!=b['type'] or a.get('identity')!=b.get('identity')):
            notes.append(e['id']+': verify transported identity across states')
        first=a.get('_lane') or a.get('location')
        last=b.get('_lane') or b.get('location')
        if a is b or not first or not last or first==last:
            if a is b or not (e.get('origin') and e.get('destination') and e['origin']!=e['destination'] and e.get('location_basis')):
                notes.append(e['id']+': specify distinct sourced origin and destination')
    paths,labels=connectors(edges,boxes,tags,W,H,notes)
    shown=[e for e in edges if e['id'] in paths]
    symbols={e['rel']:e for e in shown}
    names=s.get('legend_labels',{})
    key=[(r,names.get(r,STYLE[r][2])) for r in symbols]
    if any(e.get('uncertain') and e['rel']!='unknown' for e in shown): key.append(('_dash',names.get('_dash','tentative')))
    key.extend((c,c['label']) for c in colors)
    legend=[]
    x=36;y=H+39
    for code,label in key:
        advance=91+est_width(label,14)
        if x+advance>W and x>36: x=36;y+=35
        name='encoding-'+str(code['id']) if isinstance(code,dict) else 'rel-'+code
        legend.append(f'<g id="key-{esc(name)}">')
        if isinstance(code,dict):
            if 'fill' in code: legend.append(box((x,y-7,x+35,y+7),code['fill'],'#537087'))
            else: legend.append(f'<path d="M{x} {y}h39" stroke="{INK}" stroke-width="{float(code["width"])}"/>')
        elif code=='_dash':
            legend.append(glyph({'rel':'association','uncertain':True},[(x,y),(x+42,y)]))
        else: legend.append(glyph({'rel':code},[(x,y),(x+42,y)]))
        legend.append(txt(x+52,y+5,label,eid='keytext-'+name))
        legend.append('</g>')
        if x+advance-30>W: notes.append('shorten encoding legend text')
        x+=advance
    bottom=y+28
    foot=[]
    if s.get('caption'):
        for line in wrap_text(s['caption'],14,W-85):
            foot.append(txt(36,bottom+15,line,14,'#365668'))
            bottom+=20
    # Keep full locators and evidence in the JSON. Show a compact, editable key.
    cites=s.get('citations',[])
    if cites:
        line='   /   '.join(c['id']+'   '+str(c.get('short') or c.get('locator') or c.get('file') or '') for c in cites)
        for i,line in enumerate(wrap_text(line,13,W-90)):
            foot.append(txt(36,bottom+21,line,13,'#416278',eid=f'ref-{i}'))
            bottom+=18
    height=ceil((bottom+29)/8)*8
    meta={'generator':'drawkit.py','version':VERSION,'node_ids':list(idx),'edge_ids':list(paths),
          'sources':[{k:c[k] for k in ('id','file','locator','page') if k in c} for c in cites]}
    face=esc(s.get('font','Helvetica'))
    dims=f'width="{W:g}" height="{height:g}"'
    if s.get('width_mm'):
        mm=float(s['width_mm'])
        dims=f'width="{mm:g}mm" height="{mm*height/W:g}mm"'
    out=[f'<svg xmlns="http://www.w3.org/2000/svg" {dims} viewBox="0 0 {W:g} {height:g}" font-family="{face}">',
        '<metadata>'+esc(json.dumps(meta,ensure_ascii=False))+'</metadata>',
        '<desc>'+esc(s.get('description') or s.get('title',''))+'</desc>',
        box((0,0,W,height),'#FFFFFF',rx=0,extra='id="paper"'),'<g id="layer-title">']
    for field,sz,yy in [('title',26,40),('subtitle',15,68)]:
        if not s.get(field): continue
        size=min(sz,sz*(W-86)/max(1,est_width(s[field],sz)))
        if size<13: notes.append('shorten '+field)
        out.append(txt(36,yy,s[field],size,INK if field=='title' else '#466779',700 if field=='title' else 400,eid=field))
    out.append('</g><g id="layer-groups">')
    for i,g in enumerate(layers):
        x,t,r,b=g['_box']
        base=['#F1F6FA','#ECF6F5','#F1F4FC'][i%3]
        membrane=g.get('type')=='membrane'
        if membrane: base='#FBF3E5'
        out.extend([f'<g id="group-{g["id"]}" data-evidence="{esc(g.get("evidence",""))}">',
                    box(g['_box'],base,rx=12)])
        mid=(t+b)/2
        if membrane:
            for off in (-7,7):
                out.append(f'<path d="M{tags[i][2]+8:g} {mid+off:g} H{r-12:g}" stroke="#D0AD77" stroke-width="3"/>')
        for j,label in enumerate(g['_lines']):
            out.append(txt(x+15,mid+5+(j-(len(g['_lines'])-1)/2)*19,label,14,'#35576C',700,eid=f'lane-{i}-{j}'))
        out.append('</g>')
    out.append('</g><g id="layer-edges">')
    for e in shown:
        i=e['id']
        out.append(f'<g class="edge-group" data-edge="{i}" id="edgegroup-{i}"><title>{esc(e.get("label") or e["rel"])}</title>')
        out.append(glyph(e,paths[i],i))
        if i in labels:
            area,lines=labels[i]
            x,y=center(area)
            out.append(box(area,'#FFFFFF',rx=4))
            for j,line in enumerate(lines):
                out.append(txt(x,y+4.6+(j-(len(lines)-1)/2)*16,line,13,STYLE[e['rel']][1],400,'middle'))
        out.append('</g>')
    out.append('</g><g id="layer-nodes">')
    for n in nodes:
        k=n['id']
        b=boxes[k]
        x,y=center(b)
        role=n['type']
        fill=n.get('_fill','#FFFFFF')
        edge='#315B72'
        out.append(f'<g id="node-{k}" data-type="{esc(role)}" data-evidence="{esc(n.get("evidence",""))}" data-compartment="{esc(n["_lane"] or "")}">')
        rx={'gene':1,'complex':8,'process':16,'protein':18,'cell':28}.get(role,10)
        out.append(box(b,fill,edge,1.65,rx,f'id="shape-{k}"'))
        if role=='complex': out.append(box((b[0]+4,b[1]+4,b[2]-4,b[3]-4),'none',edge,.8,6))
        if 'encoding' in n and sum(int(fill[i:i+2],16)*f for i,f in ((1,.2126),(3,.7152),(5,.0722)))<168:
            notes.append(k+': use a lighter encoding fill for legibility')
        text=n['_lines']
        fs=n['_fs']
        y-=9 if n.get('value_label') else 0
        y0=y-(len(text)-1)*fs*.61
        role_label=n.get('tag',role.replace('_',' ')).upper()
        if est_width(role_label,11)>b[2]-b[0]-14: notes.append(k+': shorten type tag')
        out.append(txt(x,y0-8,role_label,11,'#3D5F74',700,'middle','type-'+k))
        for j,line in enumerate(text):
            ty=y0+fs*.86+j*fs*1.22
            out.append(txt(x,ty,line,fs,INK,700,'middle','text-'+k+('' if not j else '-line'+str(j+1))))
        if n.get('value_label'):
            out.append(txt(x,ty+20,n['value_label'],13,'#3D5F74',400,'middle','value-'+k))
        out.append('</g>')
    out.extend(['</g><g id="layer-legend">',f'<path d="M36 {H} H{W-36}" stroke="#BBCDD7" stroke-width="1.4"/>',
                *legend,'</g><g id="layer-sources">',*foot,'</g></svg>'])
    svg='\n'.join(out).replace('<text ',f'<text font-family="{face}" ')
    root=ET.fromstring(svg)
    ids=Counter(el.get('id') for el in root.iter() if el.get('id'))
    if any(v>1 for v in ids.values()): raise ValueError('ambiguous SVG IDs; change colliding entity IDs')
    return svg,dict(canvas=[W,height],node_bounds=boxes,connections=paths,
                     edge_labels={i:b for i,(b,_) in labels.items()},legend=[t for c,t in key],
                     nodes=len(nodes),edges=len(paths),omitted_edges=sorted(set(e['id'] for e in edges)-paths.keys()))
