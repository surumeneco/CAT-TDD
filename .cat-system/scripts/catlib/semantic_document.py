"""Pinned document structure and value analysis; never a full SVG/codec verdict."""
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from xml.parsers import expat
from catlib import semantic_json_instant as jt, semantic_types as types

HOCON='typesafe-config-1.4.3/closed'
HOCON_SHA256='8ada4c185ce72416712d63e0b5afdc5f009c0cdf405e5f26efecdf156aa5dfb6'
XML='xml-1.0/expat-2.7.1'
HOCON_RESULT='union<record<kind:enum{ok},value:json-object,syntax:json-object>,record<kind:enum{invalid}>,record<kind:enum{context-required}>,record<kind:enum{unproved}>>'
XML_RESULT='union<record<kind:enum{ok},events:sequence<json-object>>,record<kind:enum{invalid}>,record<kind:enum{doctype}>,record<kind:enum{unproved}>>'


def exact_json_hocon(text):
    """The duplicate-free JSON object subset of HOCON, with exact numbers."""
    try:value,syntax=jt.json_loads_exact(text,unique_syntax=True)
    except jt.BindingError:return None
    if type(value) is not dict:return None
    return {'kind':'ok','value':value,'syntax':syntax}


def hocon_document(text):
    exact=exact_json_hocon(text)
    if exact is not None:return exact
    jar=os.environ.get('CAT_STANDARD_HOCON_JAR')
    java=shutil.which('java')
    if not java or not jar:raise ValueError('fixed HOCON runtime unavailable')
    try:
        path=Path(jar).resolve(strict=True)
        if hashlib.sha256(path.read_bytes()).hexdigest()!=HOCON_SHA256:raise ValueError('fixed HOCON runtime mismatch')
        env=dict(os.environ)
        for key in ('JAVA_TOOL_OPTIONS','JDK_JAVA_OPTIONS','_JAVA_OPTIONS','CLASSPATH'):env.pop(key,None)
        source=Path(__file__).with_name('StandardHocon.java')
        raw=base64.b64encode(text.encode('utf-16-be','surrogatepass'))
        run=subprocess.run([java,'-cp',str(path),str(source)],input=raw,capture_output=True,env=env,check=True,timeout=30)
        result=jt.json_loads_exact(run.stdout.decode('utf-8'))
    except (OSError,subprocess.SubprocessError,ValueError) as exc:
        raise ValueError('fixed HOCON evaluation unavailable') from exc
    if not types.contains(types.parse(HOCON_RESULT),result):raise ValueError('HOCON result outside declared Domain')
    return result


class _Doctype(Exception):pass
class _Unproved(Exception):pass


def xml_document(raw):
    if expat.EXPAT_VERSION!='expat_2.7.1':raise ValueError('fixed XML runtime unavailable')
    events=[];parser=expat.ParserCreate(namespace_separator='\x1f')
    parser.namespace_prefixes=True;parser.ordered_attributes=True
    parser.buffer_text=True
    def name(s):
        parts=s.split('\x1f')
        if len(parts)==1:return {'namespace':'','local':parts[0],'prefix':''}
        return {'namespace':parts[0],'local':parts[1],'prefix':parts[2] if len(parts)==3 else ''}
    def append(kind,**fields):events.append({'kind':kind,**fields})
    def start(n,a):append('start',name=name(n),attributes=[{'name':name(a[i]),'value':a[i+1]} for i in range(0,len(a),2)])
    def text(s):
        if events and events[-1]['kind']=='text':events[-1]['value']+=s
        else:append('text',value=s)
    def declaration(version,encoding,standalone):
        if version!='1.0':raise _Unproved()
        append('xml-declaration',version=version,encoding=encoding,standalone=standalone)
    def doctype(*args):raise _Doctype()
    parser.StartElementHandler=start
    parser.EndElementHandler=lambda n:append('end',name=name(n))
    parser.CharacterDataHandler=text
    parser.StartNamespaceDeclHandler=lambda prefix,uri:append('namespace-start',prefix=prefix or '',uri=uri or '')
    parser.EndNamespaceDeclHandler=lambda prefix:append('namespace-end',prefix=prefix or '')
    parser.ProcessingInstructionHandler=lambda target,data:append('processing-instruction',target=target,value=data)
    parser.CommentHandler=lambda data:append('comment',value=data)
    parser.XmlDeclHandler=declaration
    # No entity resolver, file or network access. Report the declaration
    # before expansion; this is not a claim of validity of the remainder.
    parser.StartDoctypeDeclHandler=doctype
    parser.ExternalEntityRefHandler=doctype
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    try:parser.Parse(bytes(types.octet_values(raw)),True)
    except _Doctype:return {'kind':'doctype'}
    except (_Unproved,LookupError):return {'kind':'unproved'}
    except expat.ExpatError as exc:
        # A parser limitation or resource protection is not malformed XML.
        unproved_names=('XML_ERROR_UNKNOWN_ENCODING','XML_ERROR_INCORRECT_ENCODING','XML_ERROR_NO_MEMORY','XML_ERROR_AMPLIFICATION_LIMIT_BREACH')
        if any(exc.code==expat.errors.codes.get(getattr(expat.errors,n,'')) for n in unproved_names):return {'kind':'unproved'}
        return {'kind':'invalid'}
    return {'kind':'ok','events':events}


CSS='tinycss2-1.5.1'
CSS_RESULT='record<kind:enum{parsed},nodes:sequence<json-object>>'
RASTER='pillow-12.3.0/jpeg-turbo-3.1.4.1/webp-1.6.0/zlib-1.3.1'
RASTER_RESULT='union<record<kind:enum{decoded},frames:integer[1..]>,record<kind:enum{rejected}>,record<kind:enum{unproved}>>'


def css_document(text,mode):
    try:import tinycss2
    except ImportError as exc:raise ValueError('fixed CSS tokenizer unavailable') from exc
    if tinycss2.__version__!='1.5.1':raise ValueError('fixed CSS tokenizer mismatch')
    parse={'stylesheet':tinycss2.parse_stylesheet,'declarations':tinycss2.parse_declaration_list,'values':tinycss2.parse_component_value_list}[mode]
    def node(n):
        result={'type':n.type}
        # Numeric tokens retain their original representation, not rounded floats.
        for field in ('value','name','lower_name','at_keyword','lower_at_keyword','representation','unit','lower_unit','is_identifier','important','kind','message'):
            if hasattr(n,field):
                value=getattr(n,field)
                if type(value) in (str,bool) or value is None:result[field]=value
        for field in ('prelude','content','arguments'):
            if hasattr(n,field):
                value=getattr(n,field)
                if value is not None:result[field]=[node(child) for child in value]
        if n.type=='declaration':result['children']=[node(child) for child in n.value]
        return result
    return {'kind':'parsed','nodes':[node(n) for n in parse(text)]}


def raster_decode(raw,fmt):
    import sys
    source=Path(__file__).with_name('standard_raster_worker.py')
    try:
        run=subprocess.run([sys.executable,'-I',str(source),fmt],input=bytes(types.octet_values(raw)),capture_output=True,check=True,timeout=30)
        result=json.loads(run.stdout.decode('utf-8'))
    except (OSError,subprocess.SubprocessError,ValueError) as exc:
        raise ValueError('fixed raster evaluation unavailable') from exc
    if not types.contains(types.parse(RASTER_RESULT),result):raise ValueError('raster result outside declared Domain')
    return result
