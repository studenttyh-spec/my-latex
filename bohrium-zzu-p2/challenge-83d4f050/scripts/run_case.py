"""Assemble a real case delivery from an agent's evidence and decisions."""
from pathlib import Path
from xml.etree import ElementTree as ET
import argparse, hashlib, json, sys, time, re
from drawkit import edit_svg, discover_ids, VERSION
from records import load, save, digest, inspect, evidence, contract_fields, artifact_name, fill
from figure import render
import proof
from inspect_svg import audit

def edits_for(raw,changes,notes):
    if isinstance(changes,dict): changes=changes['edits']
    if not changes: notes.append('no edit supplied')
    for op in changes:
        if sum(key in op for key in ('remove','text','attrs'))!=1:
            raise ValueError('one operation per edit, use separate rows for combined changes')
    new,report=edit_svg(raw,changes)
    if report['missing'] or report['ambiguous_removals']: notes.append('partial or ambiguous edit; see change_record')
    if new==raw: notes.append('no source difference after edit')
    report['operations']=changes
    before={el['id'] for el in discover_ids(raw)}
    after={el['id'] for el in discover_ids(new)}
    report['removed_ids']=sorted(before-after)
    report['added_ids']=sorted(after-before)
    return new,report

def compare_ids(before,after):
    def items(raw):
        return {el.get('id'):hashlib.sha256(ET.tostring(el)).hexdigest() for el in ET.fromstring(raw).iter() if el.get('id')}
    a,b=items(before),items(after)
    return {'changed_subtrees_including_ancestors':sorted(i for i in a.keys()&b.keys() if a[i]!=b[i]),
            'unchanged_subtrees':sorted(i for i in a.keys()&b.keys() if a[i]==b[i]),
            'removed':sorted(a.keys()-b.keys()),'added':sorted(b.keys()-a.keys())}

def rebuild(s,args,case,work,out,notes,res):
    src=Path(args.input)
    fields=contract_fields(case)
    names={k:artifact_name(k,getattr(args,k+'_name'),fields) for k in ('svg','png','pdf')}
    paths={k:out/v for k,v in names.items()}
    if any(Path(path).resolve() in [p.resolve() for p in [*paths.values(),out/'before.svg']] for path in (args.source_svg,args.before) if path):
        raise ValueError('source must stay separate from generated files')
    if args.source_svg and args.before: raise ValueError('use --before for redraws or --source-svg for edits')
    changes=res['change_record']
    checks=res['compliance_checks']
    art=res['artifacts']
    if args.source_svg:
        before_path=Path(args.source_svg)
        original=before_path.read_bytes().decode('utf8')
        checks['original_svg_sha256']=digest(before_path)
        if not args.edits: raise ValueError('provide --edits for the source copy')
        if not any(s.get(k) for k in ('nodes','edges','elements')): notes.append('supply --spec mapping source elements to evidence')
        svg,report=edits_for(original,load(args.edits),notes)
        changes.append(dict(action='selective_edit',source=str(before_path),**report))
    else:
        if not s.get('nodes'): raise ValueError('read original work order; provide an agent-authored graph via --spec')
        s.setdefault('edges',[])
        svg,layout=render(s,notes)
        checks['geometry']=layout
        changes.append(dict(action='render',version=VERSION,spec='source-map.json',reason=s.get('revision_note','source-grounded drawing')))
        original=svg
        if args.before:
            original=Path(args.before).read_bytes().decode('utf8')
        if args.edits:
            svg,report=edits_for(svg,load(args.edits),notes)
            changes.append(dict(action='selective_edit',**report))
    if args.source_svg or args.before or args.edits:
        (out/'before.svg').write_bytes(original.encode('utf8'))
        art['before']='before.svg'
        changes.append(dict(action='compare',before_sha256=digest(out/'before.svg'),**compare_ids(original,svg)))
    target=paths['svg']
    if target.name=='before.svg': raise ValueError('reserve before.svg for original')
    target.write_bytes(svg.encode('utf8'))
    res['editable_source']=res['export_svg']=str(target)
    art['editable_source']=str(target)
    checks['svg_sha256']=digest(target)
    changes[-1]['after_sha256']=checks['svg_sha256']
    if args.source_svg and digest(before_path)!=checks['original_svg_sha256']: notes.append('input changed during build')
    def clean(o):
        if isinstance(o,dict): return {k:clean(v) for k,v in o.items() if not k.startswith('_')}
        if isinstance(o,list): return [clean(v) for v in o]
        return o
    save(out/'source-map.json',clean(s))
    art['source_map']='source-map.json'
    sources,content=evidence(src,s,notes)
    res['sources']=sources
    res['content_map']=content
    root=ET.fromstring(svg)
    ids=[el.get('id') for el in root.iter() if el.get('id')]
    if len(ids)!=len(set(ids)): notes.append('duplicate SVG id')
    texts=[el for el in root.iter() if el.tag.split('}')[-1]=='text']
    checks['svg']=dict(text_objects=len(texts),unique_ids=len(set(ids)),layers=[i for i in ids if i.startswith('layer-')],
                       font=root.get('font-family'),viewBox=root.get('viewBox'))
    if not texts: notes.append('no editable text found')
    for section in ('nodes','edges','groups','elements'):
        for item in content.get(section,[]):
            key=item['svg_id']
            if key not in ids: notes.append('mapped element absent: '+key)
    if 'geometry' in checks: content['legend']=checks['geometry']['legend']
    try:
        qa=audit(target,s,content,sources,checks.get('geometry'),original if args.source_svg else None,
                 report if args.source_svg else None,args.claims)
        save(out/'semantic-audit.json',qa)
        art['semantic_audit']='semantic-audit.json'
        checks['readback']=dict(status=qa['status'],indexed=len(qa['by_element']),issues=qa['issues'],
                                requirements=len(qa.get('requirements',[])),scope=qa['scope'])
        if args.claims:
            save(out/'claims.json',load(args.claims))
            art['claims']='claims.json'
        notes.extend(qa['issues'])
    except Exception as e:
        notes.append('final SVG review incomplete: '+str(e))
    if not args.source_svg and not args.edits:
        # Real, reversible label edit on a disposable copy; never mutate the original.
        key='text-'+s['nodes'][0]['id']
        temp,rep=edit_svg(svg,[{'id':key,'text':'Edit probe'}])
        if temp==svg or rep['missing']: notes.append('text edit probe failed')
        checks['edit_probe']={'on_copy':True,'id':key,'verified':temp!=svg and not rep['missing'],
                              'diff':compare_ids(svg,temp),'final_source_unchanged':digest(target)==checks['svg_sha256']}
    output=proof.export(target,paths['png'],paths['pdf'],args.dpi or s.get('dpi',300),args.width_px or s.get('width_px'))
    checks['exports']=output
    for fmt in ('png','pdf'):
        file=paths[fmt]
        if output[fmt].get('exists') and file.is_file():
            res['export_'+fmt]=str(file)
            art['export_'+fmt]=str(file)
            res['export_artifact'][fmt]=str(file)
        else: notes.append('missing '+fmt)
    notes.extend(output['issues'])
    if not output['ok']: notes.append('inspect export diagnostics')
    if output['pdf'].get('text_extractable') and texts:
        # Catch silent glyph substitutions which nonblank previews alone cannot detect.
        import fitz
        norm=lambda t: re.sub(r'\s+','',t).casefold()
        with fitz.open(paths['pdf']) as doc:
            found=norm(doc[0].get_text())
            labels=[norm(''.join(el.itertext())) for el in texts]
            absent=[t for t in labels if t and t not in found]
            checks['pdf_text_check']={'objects':len(labels),'not_found_verbatim':absent[:20]}
            if absent:
                output['notes'].append('Check text extraction order and substituted glyphs against PNG and PDF.')
            if '\ufffd' in found: notes.append('PDF replacement characters: verify font coverage')
    checks['visual_review']='automatic raster checks only; inspect actual labels, directions and clipping'
    checks['reviewed_files']={p.name:digest(p) for p in list(paths.values())+[out/n for n in
                                 ('source-map.json','semantic-audit.json','before.svg','claims.json')
                                 if n in art.values()] if p.is_file()}
    if args.review: apply_review(args.review,checks,notes)
    res['summary']=s.get('summary') or s.get('caption') or s.get('title') or 'See content_map and change_record'

def apply_review(path,checks,notes):
    review=load(path)
    if review.get('svg_sha256')!=checks.get('svg_sha256') or not review.get('svg_sha256'):
        notes.append('review belongs to another SVG; repeat visual inspection')
        return
    if not isinstance(review.get('unresolved'),list) or not any(v for k,v in review.items() if k not in ('svg_sha256','unresolved')):
        notes.append('review needs actual observations and an unresolved array')
        return
    checks['visual_review']=review
    notes.extend(str(x) for x in review['unresolved'])

def finalize(args,src,out,work):
    """Attach observed findings only if the exact material and all exports still match."""
    res=load(out/'result.json')
    checks=res['compliance_checks']
    notes=list(res.get('partial_notes',[]))
    try:
        if not args.review: raise ValueError('provide --review after inspecting PNG and PDF')
        files=checks.get('reviewed_files',{})
        if not files:raise ValueError('rebuild before review')
        for folder,table in ((out,files),(src,checks.get('input_sha256',{})),
                             (src,{c['file']:c.get('sha256') for c in res['sources']})):
            for name,hashcode in table.items():
                path=(folder/name).resolve()
                if folder.resolve() not in path.parents or not path.is_file() or digest(path)!=hashcode:
                    raise ValueError('changed or missing file '+name+', rebuild before reviewing')
        apply_review(args.review,checks,notes)
    except Exception as exc:notes.append(str(exc))
    res['status']='partial' if notes else 'ok'
    res['partial_notes']=res['exceptions']=list(dict.fromkeys(notes))
    save(out/'result.json',res)
    save(work/'run_log.json',dict(case_id=res['case_id'],status=res['status'],notes=notes,checks=checks))
    print(json.dumps(dict(status=res['status'],notes=notes,files_checked=len(checks.get('reviewed_files',{}))),ensure_ascii=False))
    return int(bool(notes))

def run(args):
    start=time.monotonic()
    src,out,work=map(Path,(args.input,args.output,args.work))
    if out.resolve()==src.resolve() or src.resolve() in out.resolve().parents:
        raise ValueError('choose output outside input')
    out.mkdir(parents=True,exist_ok=True)
    work.mkdir(parents=True,exist_ok=True)
    if args.finalize:return finalize(args,src,out,work)
    if args.inspect:
        print(json.dumps(inspect(src,work),ensure_ascii=False,indent=1))
        return 0
    notes=[]
    case,s={},{}
    res=dict(case_id=None,status='partial',editable_source=None,export_artifact={},content_map={},compliance_checks={},
             exceptions=[],change_record=[],sources=[],uncertainty=[],artifacts={},summary='No complete drawing')
    try:
        case=load(src/'case.json')
        if not isinstance(case,dict): raise ValueError('case must be an object')
        res['case_id']=case.get('case_id',case.get('id'))
        if res['case_id'] is None: notes.append('missing input case_id')
        workorder=src/'artifacts'/'figure-workorder.json'
        res['compliance_checks']['input_sha256']={str(x.relative_to(src)):digest(x) for x in
            (src/'case.json',src/'task.md',workorder,src/'figure-workorder.json') if x.is_file()}
        s=load(args.spec) if args.spec else (case.get('graph_spec') or case.get('diagram_spec') or {})
        if not isinstance(s,dict): raise ValueError('--spec must be an object')
        res['uncertainty']=s.get('uncertainty',case.get('uncertainty',[]))
        notes.extend(s.get('exceptions',[]))
        rebuild(s,args,case,work,out,notes,res)
    except Exception as exc:
        notes.append(f'{type(exc).__name__}: {exc}')
    res['compliance_checks']['elapsed_build_seconds']=round(time.monotonic()-start,3)
    fill(res,case if isinstance(case,dict) else {},s if isinstance(s,dict) else {},notes)
    save(out/'result.json',res)
    save(work/'run_log.json',{'case_id':res['case_id'],'status':res['status'],'notes':res['partial_notes'],
                               'checks':res['compliance_checks']})
    print(json.dumps({'result':str(out/'result.json'),'status':res['status'],'notes':res['partial_notes'],
                      'svg_sha256':res['compliance_checks'].get('svg_sha256'),'artifacts':res['artifacts']},ensure_ascii=False))
    return int(res['status']!='ok')

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--input',default='/input')
    ap.add_argument('--output',default='/app/output')
    ap.add_argument('--work',default='/app/work')
    ap.add_argument('--inspect',action='store_true')
    ap.add_argument('--finalize',action='store_true')
    ap.add_argument('--claims')
    for k in ('spec','source-svg','edits','before','review','svg-name','png-name','pdf-name'): ap.add_argument('--'+k)
    for k in ('dpi','width-px'): ap.add_argument('--'+k,type=int)
    sys.exit(run(ap.parse_args()))
