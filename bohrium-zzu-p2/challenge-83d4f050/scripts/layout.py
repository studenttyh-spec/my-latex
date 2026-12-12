"""Compartment rows, editable overrides and obstacle-aware orthogonal routing."""
from heapq import heappush, heappop
from collections import defaultdict
from math import ceil
from drawkit import wrap_text, est_width

def rect(x,y,w,h):
    return (x,y,x+w,y+h)

def grow(b,p):
    x,y,X,Y=b
    return x-p,y-p,X+p,Y+p

def overlap(a,b):
    return min(a[2],b[2])>max(a[0],b[0]) and min(a[3],b[3])>max(a[1],b[1])

def segment(p,q,pad=.25):
    x,y=p
    X,Y=q
    return grow((min(x,X),min(y,Y),max(x,X),max(y,Y)),pad)

def center(b):
    x,y,X,Y=b
    return ((X+x)/2,(Y+y)/2)

def plan(spec,notes):
    nodes,edges=spec['nodes'],spec['edges']
    groups=spec.get('groups',[])
    named={g['id']:g for g in groups}
    for n in nodes:
        gs=[g['id'] for g in groups if n['id'] in g.get('nodes',[])]
        if n.get('compartment') and n['compartment'] not in gs: gs.append(n['compartment'])
        if len(gs)>1: notes.append(f"{n['id']}: conflicting placements {gs}. Use separate states for transport.")
        if gs and gs[0] not in named: raise ValueError(f"unknown group {gs[0]}")
        n['_lane']=gs[0] if gs else None
        if groups and not gs: notes.append(f"{n['id']}: location not assigned")
    # Retain named regions from the caller. Without bands, group by directed depth.
    rank={n['id']:0 for n in nodes}
    if not groups:
        parents=defaultdict(list)
        for e in edges:
            if e['rel'] not in ('binding','association','unknown') and not e.get('feedback'):
                parents[e['to']].append(e['from'])
        done=set()
        def visit(i,seen):
            if i in done: return rank[i]
            if i in seen: return -1
            rank[i]=max([visit(j,seen|{i})+1 for j in parents[i]]+[0])
            done.add(i)
            return rank[i]
        for i in rank: visit(i,set())
    if groups:
        rows=[g['id'] for g in groups]
        if any(n['_lane'] is None for n in nodes): rows.append(None)
        ncols=max(sum(n['_lane']==k for n in nodes) for k in rows)
        cols=max([min(5,ncols)]+[int(n.get('col',0))+1 for n in nodes])
        gutter=max([132]+[min(208,est_width(g['label'],14)+44) for g in groups])
    else:
        rows=[]
        cols=max(rank.values())+1
        gutter=0
    cell=max(206,float(spec.get('node_width',212)))
    gap=max([112]+[min(204,max(est_width(t,13) for t in wrap_text(e.get('label',''),13,153))+26) for e in edges])
    dx=cell+gap
    width=max(840,gutter+cols*dx+20)
    pad=(width-gutter-dx*cols)/2+gutter+gap/2
    for n in nodes:
        p=n.get('pos')
        w=float(p[2]) if p and len(p)==4 else cell
        fs=n['_fs']=float(n.get('font_size',16))
        lines=n['_lines']=wrap_text(n['label'],fs,w-32)
        h=max(68,40+len(lines)*fs*1.22+(19 if n.get('value_label') else 0))
        if p and len(p)==4:
            if p[3]<h-8: notes.append(n['id']+': increase manual height for label and kind')
            h=max(h,p[3])
        if max(est_width(s,fs) for s in lines)>w-20: notes.append(n['id']+': widen label box or use sourced short name')
        n['_wh']=(w,h)
    y=106
    if rows:
        for row in rows:
            g=named.get(row)
            line=[n for n in nodes if n['_lane']==row]
            busy=set()
            for i,n in enumerate(line):
                r=int(n.get('row',i//cols))
                c=float(n.get('col',i%cols+(cols-len(line))/2 if len(line)<cols else i%cols))
                if 'col' not in n:
                    while (r,c) in busy:
                        c+=1
                        if c>=cols: c=0;r+=1
                busy.add((r,c))
                n['_grid']=(r,c)
            height=max([68]+[n['_wh'][1] for n in line])
            step=height+76
            h=(1+max([0]+[n['_grid'][0] for n in line]))*step
            if g:
                g['_box']=rect(*g.get('rect',[24,y,width-48,h]))
                if g.get('rect') and not all(n.get('pos') for n in line):
                    notes.append(row+': manual band needs matching node positions')
            for n in line:
                r,c=n['_grid']
                n['_auto']=(pad+c*dx,y+r*step+(step-n['_wh'][1])/2)
            y+=h+12
    else:
        stacks=defaultdict(list)
        for n in nodes: stacks[int(n.get('col',rank[n['id']]))].append(n)
        rh=max(n['_wh'][1] for n in nodes)+72
        levels=max(map(len,stacks.values()))
        for col,members in stacks.items():
            for i,n in enumerate(members):
                row=float(n.get('row',i+(levels-len(members))/2))
                n['_auto']=(pad+dx*col,140+row*rh)
    boxes={}
    for n in nodes:
        x,y=(n.get('pos') or n['_auto'])[:2]
        b=rect(x,y,*n['_wh'])
        lane=named.get(n['_lane'])
        if lane:
            l,t,r,d=lane['_box']
            if not (l<=x and t<=y and b[2]<=r and b[3]<=d):
                notes.append(n['id']+': outside '+lane['id'])
        if x<16 or y<90: notes.append(n['id']+': move right/down from canvas or heading')
        for k,prior in boxes.items():
            if overlap(b,prior): notes.append('overlap: '+k+' / '+n['id'])
        boxes[n['id']]=b
    bands=[g['_box'] for g in groups]
    W=max([width]+[b[2]+46 for b in list(boxes.values())+bands])
    H=max([b[3]+40 for b in list(boxes.values())+bands])
    tags=[]
    for g in groups:
        x,t,r,b=g['_box']
        lines=wrap_text(g['label'],14,gutter-32)
        g['_lines']=lines
        size=max(est_width(line,14) for line in lines)
        tag=rect(x+8,(t+b)/2-len(lines)*10-4,size+14,len(lines)*20+8)
        tags.append(tag)
        if any(overlap(tag,bx) for bx in boxes.values()): notes.append(g['id']+': lane label obstructed')
    return ceil(W/8)*8,H,boxes,tags

def strip(pts):
    out=[]
    for p in pts:
        if out and out[-1]==p: continue
        if len(out)>1 and any(out[-2][j]==out[-1][j]==p[j] for j in (0,1)): out.pop()
        out.append(p)
    return out

def ports(box,taken):
    x,y,X,Y=box
    a,b=center(box)
    for point,d in [((x,b),(-1,0)),((X,b),(1,0)),((a,y),(0,-1)),((a,Y),(0,1))]:
        shifts=(0,-14,14,-28,28) if d[1] else (0,-13,13)
        for off in shifts:
            p=(point[0]+abs(d[1])*off,point[1]+abs(d[0])*off)
            if p in taken: continue
            yield p,(p[0]+d[0]*17,p[1]+d[1]*17),abs(off)*2.5
            break

def route(a,b,boxes,used,taken,W,H):
    """Sparse visibility grid. Nodes and compartment labels are hard obstacles."""
    obs=[grow(bb,9) for bb in boxes]
    first=list(ports(a,taken))
    last=list(ports(b,taken))
    if a==b:
        first=first[:1]
        last=last[2:3]
    xs={16,W-16}
    ys={91,H-14}
    for x,y,X,Y in obs:
        xs.update((x-9,X+9))
        ys.update((y-9,Y+9))
    for p,q,_ in first+last:
        xs.add(q[0]);ys.add(q[1])
    xs=sorted(x for x in xs if 12<=x<=W-12)
    ys=sorted(y for y in ys if 88<=y<=H-12)
    def free(p):
        return p[0] in xs and p[1] in ys and not any(x<p[0]<X and y<p[1]<Y for x,y,X,Y in obs)
    goals={q:(p,c) for p,q,c in last if free(q)}
    if not goals: return None
    queue=[]
    seen={}
    def push(cost,pt,d,pts):
        if cost>=seen.get((pt,d),1e12): return
        seen[pt,d]=cost
        h=min(abs(pt[0]-x)+abs(pt[1]-y) for x,y in goals)
        heappush(queue,(cost+h,cost,pt,d,pts))
    for p,q,c in first:
        if free(q): push(c,q,0 if p[1]==q[1] else 1,[p,q])
    best=1e12
    result=None
    while queue:
        est,cost,p,d,pts=heappop(queue)
        if est>=best: break
        if cost>seen[p,d]: continue
        if p in goals:
            end,extra=goals[p]
            score=cost+extra+34*((0 if end[1]==p[1] else 1)!=d)
            if score<best:
                best,result=score,strip(pts+[end])
        for k,arr in enumerate((xs,ys)):
            i=arr.index(p[k])
            for j in (i-1,i+1):
                if not 0<=j<len(arr): continue
                q=(arr[j],p[1]) if k==0 else (p[0],arr[j])
                if q==pts[-2]: continue
                line=segment(p,q)
                if any(overlap(line,o) for o in obs): continue
                penalty=0
                for prev,axis in used:
                    if overlap(line,prev): penalty+=240 if k==axis else 112
                push(cost+abs(p[k]-q[k])+penalty+34*(d!=k),q,k,pts+[q])
    return result

def connectors(edges,boxes,tags,W,H,notes):
    taken=set()
    ink=[]
    paths={}
    obs=list(boxes.values())+tags
    def priority(e):
        a,b=(center(boxes[e[k]]) for k in ('from','to'))
        return bool(e.get('feedback')),abs(a[0]-b[0])+abs(a[1]-b[1])
    for e in sorted(edges,key=priority):
        a,b=boxes[e['from']],boxes[e['to']]
        pts=e.get('route') or route(a,b,obs,ink,taken,W,H)
        if not pts or len(pts)<2:
            notes.append(e['id']+': no free channel. Spread nodes or specify route, edge withheld')
            continue
        pts=[tuple(p) for p in pts]
        def anchored(p,b):
            return (b[0]<=p[0]<=b[2] and p[1] in (b[1],b[3])) or (b[1]<=p[1]<=b[3] and p[0] in (b[0],b[2]))
        if not anchored(pts[0],a) or not anchored(pts[-1],b):
            notes.append(e['id']+': incorrect start/end anchor')
        if any(x<6 or x>W-6 or y<80 or y>H-5 for x,y in pts): notes.append(e['id']+': outside plot area')
        for p,q in zip(pts,pts[1:]):
            if p[0]!=q[0] and p[1]!=q[1]: notes.append(e['id']+': non-orthogonal custom segment')
            line=segment(p,q,1)
            for key,box in boxes.items():
                if overlap(line,grow(box,-2)): notes.append(e['id']+': line through '+key)
            k=int(p[0]==q[0])
            if any(overlap(line,prior) and axis==k and min(line[2+k],prior[2+k])-max(line[k],prior[k])>9 for prior,axis in ink):
                notes.append(e['id']+': line overlaps another connector')
            ink.append((line,k))
        paths[e['id']]=pts
        taken.update([pts[0],pts[-1]])
    reserved=obs+[grow(b,1) for b,_ in ink]
    labels={}
    for e in edges:
        pts=paths.get(e['id'])
        if not pts or not e.get('label'): continue
        lines=wrap_text(e['label'],13,153)
        w=max(est_width(s,13) for s in lines)+12
        h=16*len(lines)+3
        def candidates():
            for p,q in sorted(zip(pts,pts[1:]),key=lambda pq:-sum(abs(a-b) for a,b in zip(*pq))):
                for f in (.5,.35,.65,.2,.8):
                    x,y=(p[i]+f*(q[i]-p[i]) for i in (0,1))
                    for gap in (7,15,23):
                        for sign in (1,-1):
                            if p[0]==q[0]:
                                yield rect(x+gap if sign>0 else x-gap-w,y-h/2,w,h)
                            else:
                                yield rect(x-w/2,y-h-gap if sign>0 else y+gap,w,h)
        candidate=next((r for r in candidates() if 12<r[0] and r[2]<W-12 and 86<r[1] and r[3]<H-6
                        and not any(overlap(grow(r,2),b) for b in reserved)),None)
        if candidate:
            labels[e['id']]=(candidate,lines)
            reserved.append(candidate)
        else:
            notes.append(e['id']+': label requires space. Shorten or move adjacent nodes')
    return paths,labels
