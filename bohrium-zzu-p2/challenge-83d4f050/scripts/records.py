"""Public-file provenance and actual output-contract handling."""
from pathlib import Path
import hashlib, json, re, shutil, subprocess
from xml.etree import ElementTree as ET

def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def save(path,obj):
    Path(path).write_text(json.dumps(obj,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf8')
def digest(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for chunk in iter(lambda:f.read(1<<20),b''): h.update(chunk)
    return h.hexdigest()
def safe_file(root,name):
    p=(root/name).resolve()
    p.relative_to(root.resolve())
    if not p.is_file(): raise FileNotFoundError(name)
    return p
def pdf_text(file,page=None):
    try:
        import fitz
        with fitz.open(file) as doc:
            return [doc[i].get_text() for i in ([int(page)-1] if page else range(len(doc)))]
    except (ImportError,AttributeError):
        if not shutil.which('pdftotext'): raise ValueError('use material viewer or available OCR')
        scope=['-f',str(page),'-l',str(page)] if page else []
        raw=subprocess.check_output(['pdftotext','-layout',*scope,str(file),'-'],timeout=40)
        return raw.decode('utf8','replace').rstrip('\x0c').split('\x0c')
def inspect(root,work):
    files=[]
    for file in sorted(root.rglob('*')):
        if not file.is_file() or file.is_symlink(): continue
        rel=file.relative_to(root).as_posix()
        rec=dict(file=rel,bytes=file.stat().st_size,sha256=digest(file))
        if file.suffix.lower()=='.pdf':
            try:
                pages=pdf_text(file)
                rec['image_or_sparse_pages']=[i for i,p in enumerate(pages,1) if len(p.strip())<80]
                dest=work/f'paper-{len(files):02d}.txt'
                dest.write_text('\n'.join(f'\n== physical page {i} ==\n{p}' for i,p in enumerate(pages,1)),encoding='utf8')
                rec['text_index']=str(dest)
            except Exception as ex: rec['extraction_issue']=str(ex)
        if file.suffix.lower()=='.svg':
            try: rec['svg_ids']=[el.get('id') for el in ET.parse(file).iter() if el.get('id')]
            except ET.ParseError as ex: rec['parse_issue']=str(ex)
        files.append(rec)
    save(work/'inventory.json',files)
    return [{'file':f['file'],'pages_index':f.get('text_index'),'check':f.get('extraction_issue') or f.get('image_or_sparse_pages')} for f in files]

def flat(value):
    return re.sub(r'\s+','',str(value).replace('\u00ad','')).casefold()

def evidence(root,s,notes):
    citations={}
    cache={}
    for c in s.get('citations',[]):
        row=dict(c)
        key=row['id']
        if key in citations: raise ValueError('duplicate citation '+key)
        citations[key]=row
        try:
            path=safe_file(root,c['file'])
            row['sha256']=digest(path)
            if not c.get('locator'): raise ValueError('specify section, line, figure/panel, or row')
            page=int(c.get('page',0))
            if path.suffix.lower()=='.pdf' and page<1: raise ValueError('give one-based PDF page')
            if not c.get('quote'):
                if not c.get('observation'): raise ValueError('supply short anchor or visual observation')
                row['check']='file verified; visual interpretation by agent, not text-verified'
                continue
            if (path,page) not in cache:
                if path.suffix.lower()=='.pdf': text=pdf_text(path,page)[0]
                else: text=path.read_text(encoding='utf-8-sig')
                cache[path,page]=text
            text=cache[path,page]
            loc=re.fullmatch(r'lines?\s+(\d+)(?:[-–](\d+))?',c['locator'],re.I)
            if loc: text='\n'.join(text.splitlines()[int(loc[1])-1:int(loc[2] or loc[1])])
            if flat(c['quote']) not in flat(text): raise ValueError('anchor not found at supplied location; recheck PDF/text')
            row['check']='anchor match; semantic interpretation by agent'
        except Exception as ex:
            row['check']='unconfirmed: '+str(ex)
            notes.append(f'{key}: {row["check"]}')
    if not citations: notes.append('no traceable material citations')
    content={}
    for name,prefix in [('nodes','node-'),('edges','edge-'),('groups','group-'),('encodings',''),('elements','')]:
        if name=='elements' and not s.get(name): continue
        items=[]
        for obj in s.get(name,[]):
            item={k:v for k,v in obj.items() if not k.startswith('_')}
            item['svg_id']=prefix+item['id'] if name!='encodings' else 'layer-legend'
            ev=item.get('evidence',[])
            refs=[ev] if isinstance(ev,str) else ev
            if not refs or any(k not in citations for k in refs):
                notes.append(item['svg_id']+': missing or unknown citation')
            if name=='nodes' and obj.get('_lane'): item['compartment']=obj['_lane']
            items.append(item)
        content[name]=items
    for k in ['title','caption','conditions','omissions','interpretation','mapping','decision_log']:
        if s.get(k): content[k]=s[k]
    return list(citations.values()),content

def contract_fields(case):
    val=case.get('output_contract',{})
    if isinstance(val,dict):
        if isinstance(val.get('properties'),dict):
            fields=dict(val['properties'])
            if isinstance(val.get('required'),list):
                for name in val['required']:
                    if isinstance(name,str):fields.setdefault(name,None)
            return fields
        if isinstance(val.get('fields'),(dict,list)) and len(val)<=3: return contract_fields({'output_contract':val['fields']})
        if isinstance(val.get('required'),list) and len(val)==1: val=val['required']
        else: return val
    result={}
    for k in val if isinstance(val,list) else [val]:
        if isinstance(k,str): result[k]=None
        if isinstance(k,dict):
            name=k.get('name') or k.get('field') or k.get('key')
            if name: result[name]=k
            else: result.update(k)
    return result

def artifact_name(ext,explicit,fields):
    if explicit: name=explicit
    else:
        values=[v for v in fields.values() if isinstance(v,str) and re.fullmatch(r'(?:/app/output/)?[\w.-]+\.'+ext,v,re.I)]
        name=Path(values[0]).name if values else ('diagram' if ext=='svg' else 'preview')+'.'+ext
    if not re.fullmatch(r'[\w .-]+\.'+ext,name,re.I) or name.startswith('.'): raise ValueError('give a plain output basename for '+ext)
    return name
def typed(v,rule,path,notes):
    """Validate the explicit structural subset. Descriptions remain instructions for the reader."""
    if isinstance(rule,str):rule={'type':rule}
    if not isinstance(rule,dict):return
    kinds={'string':isinstance(v,str),'array':isinstance(v,list),'object':isinstance(v,dict),'number':type(v) in (float,int),
           'integer':type(v) is int,'boolean':type(v) is bool,'null':v is None,'list':isinstance(v,list),'dict':isinstance(v,dict)}
    expected=rule.get('type')
    options=expected if isinstance(expected,list) else [expected]
    if options and all(isinstance(k,str) and k in kinds for k in options) and not any(kinds[k] for k in options):
        notes.append(path+' expected '+str(expected));return
    if isinstance(rule.get('enum'),list) and v not in rule['enum']:notes.append(path+' outside allowed values')
    if 'const' in rule and v!=rule['const']:notes.append(path+' does not match const')
    if isinstance(v,dict):
        if isinstance(rule.get('required'),list):
            for field in rule['required']:
                if isinstance(field,str) and field not in v:notes.append(path+' missing '+field)
        for key,child in (rule.get('properties') or {}).items():
            if key in v:typed(v[key],child,path+'.'+key,notes)
    if isinstance(v,list):
        if len(v)<rule.get('minItems',0):notes.append(path+' has too few items')
        if isinstance(rule.get('items'),dict):
            for i,q in enumerate(v):typed(q,rule['items'],path+'['+str(i)+']',notes)

def fill(result,case,s,notes):
    fields=contract_fields(case)
    aliases={'source_svg':'editable_source','svg':'editable_source','preview_png':'export_png','png':'export_png','pdf':'export_pdf',
             'preview_pdf':'export_pdf','evidence_sources':'sources','change_log':'change_record','edit_record':'change_record',
             'checks':'compliance_checks','uncertainties':'uncertainty','exports':'export_artifact'}
    extra=s.get('contract_values') or {}
    if not isinstance(extra,dict):extra={};notes.append('contract_values must be an object')
    result['status']='partial' if notes else 'ok'
    for key,rule in fields.items():
        if key not in result and key in aliases:result[key]=result.get(aliases[key])
        if key in extra and key in result and extra[key]!=result[key]:
            notes.append('cannot replace observed field '+key)
        if key not in result: result[key]=extra.get(key)
        if result[key] is None or result[key]=='': notes.append('unfilled contract field: '+key)
        else:
            try:typed(result[key],rule,key,notes)
            except (ValueError,TypeError,AttributeError):notes.append('inspect contract structure: '+key)
    result['contract_keys_present']=list(fields)
    result['status']='partial' if notes else 'ok'
    result['partial_notes']=list(dict.fromkeys(map(str,notes)))
    result['exceptions']=result['partial_notes']
    return result
