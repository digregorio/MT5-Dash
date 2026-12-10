"""Strict TOML boundary for the public CLI; inherited contracts stay unchanged."""
from collections.abc import Mapping
from dataclasses import MISSING, fields, is_dataclass
from datetime import datetime
import math
from pathlib import Path
import tomllib
from types import UnionType
from typing import ForwardRef, Literal, Union, get_args, get_origin, get_type_hints

from .contracts import AcquisitionSpec, Config, DatasetSpec, ResearchError, RunSpec

_TIMES = {'start','end','closed_at_utc','metadata_asof'}
_TERMINAL = {'executable':str,'expected_data_directory':str,'forbidden_executables':list,
             'forbidden_data_directories':list,'exclusive_research_ack':bool,
             'policy_exception_reference':str,'provisioning_approval_reference':str}


def _fail():
    raise ResearchError('invalid_config')


def _json(value):
    if value is None or type(value) in (str,bool,int): return value
    if type(value) is float and math.isfinite(value): return value
    if isinstance(value,list): return [_json(v) for v in value]
    if isinstance(value,dict) and all(type(k) is str for k in value): return {k:_json(v) for k,v in value.items()}
    _fail()


def _decode(annotation,value,field=''):
    if annotation == Config: return _json(value) if isinstance(value,dict) else _fail()
    if isinstance(annotation,ForwardRef) and annotation.__forward_arg__ == 'JSONValue': return _json(value)
    origin, args = get_origin(annotation), get_args(annotation)
    if annotation is int and field in _TIMES and isinstance(value,(str,datetime)):
        try:
            date = datetime.fromisoformat(value) if isinstance(value,str) else value
            if date.tzinfo is None or date.utcoffset() is None or date.microsecond: _fail()
            stamp = date.timestamp()
            if not math.isfinite(stamp) or stamp != int(stamp): _fail()
            return int(stamp)
        except (ValueError,OverflowError): _fail()
    if origin in (Union,UnionType):
        for choice in args:
            try: return _decode(choice,value,field)
            except ResearchError: pass
        _fail()
    if annotation is type(None):
        if value is None: return None
        _fail()
    if origin is Literal:
        if any(type(value) is type(v) and value == v for v in args): return value
        _fail()
    if origin is tuple:
        if not isinstance(value,list): _fail()
        if len(args)==2 and args[1] is Ellipsis: return tuple(_decode(args[0],v) for v in value)
        if len(value)!=len(args): _fail()
        return tuple(_decode(t,v) for t,v in zip(args,value))
    if origin is list:
        if not isinstance(value,list): _fail()
        return [_decode(args[0],v) for v in value]
    if origin in (dict,Mapping):
        if not isinstance(value,dict): _fail()
        return {_decode(args[0],k):_decode(args[1],v) for k,v in value.items()}
    if isinstance(annotation,type) and is_dataclass(annotation):
        if not isinstance(value,dict): _fail()
        model_fields = {f.name:f for f in fields(annotation)}
        if set(value)-model_fields.keys(): raise ResearchError('unknown_fields')
        hints = get_type_hints(annotation)
        value = dict(value)
        # TOML has no null. Omission is permitted only for annotated nullable
        # fields (e.g. gross_only's absent cost_profile), not required modes.
        for k,f in model_fields.items():
            if f.default is MISSING and f.default_factory is MISSING and k not in value:
                if type(None) in get_args(hints[k]): value[k] = None
                else: _fail()
        return annotation(**{k:_decode(hints[k],v,k) for k,v in value.items()})
    if annotation is float and type(value) in (int,float) and math.isfinite(value): return value
    if annotation in (str,int,bool) and type(value) is annotation: return value
    _fail()


def load_config(path:Path,*,kind:str,contents:bytes|None=None)->Config:
    models = {'acquire':AcquisitionSpec,'dataset':DatasetSpec,'run':RunSpec}
    if kind not in models: _fail()
    try:
        path = Path(path).absolute()
        if contents is None:
            with path.open('rb') as stream: raw = tomllib.load(stream)
        else:
            if type(contents) is not bytes: _fail()
            raw = tomllib.loads(contents.decode('utf-8'))
    except (OSError,ValueError): raise ResearchError('invalid_config_file') from None
    required = {'schema_version','root','spec'} | ({'archive'} if kind=='acquire' else {'destination'} if kind=='dataset' else set())
    if set(raw) != required: raise ResearchError('unknown_or_missing_fields')
    if type(raw['schema_version']) is not int or raw['schema_version']!=1: raise ResearchError('unsupported_schema')
    from .artifacts import research_path
    root = raw['root']
    if not isinstance(root,str) or not root.strip(): _fail()
    # Relative filesystem paths are relative to the configuration, not cwd.
    # Resolve explicit '..' in configuration paths, but never follow aliases.
    def location(value):
        if not isinstance(value,str) or not value.strip(): _fail()
        import os
        return research_path(Path(os.path.abspath(path.parent/value)))
    result = {'schema_version':1,'root':location(root)}
    for name in required-{'schema_version','root','spec'}:
        selected = location(raw[name])
        if not selected.is_relative_to(result['root']): raise ResearchError('unsafe_path')
        result[name] = selected
    spec = _decode(models[kind],raw['spec'])
    if kind=='acquire':
        if set(spec.terminal)!=set(_TERMINAL): _fail()
        for k,t in _TERMINAL.items():
            v = spec.terminal[k]
            if t is list:
                if not isinstance(v,tuple) or not v or any(not isinstance(p,str) or not p.strip() for p in v): _fail()
            elif type(v) is not t: _fail()
        from .acquisition import plan_chunks
        plan_chunks(spec)
    elif kind=='dataset':
        from .datasets import _validate_spec
        spec = _validate_spec(spec)
    else:
        from .evaluation import _validate_protocol
        _validate_protocol(spec.protocol)
        if spec.workers not in (1,2) or spec.memory_budget_mb < 1 or not spec.variants: _fail()
        if len({v.variant_id for v in spec.variants}) != len(spec.variants): _fail()
        if spec.cost_mode=='net_scenarios':
            from .costs import _validate_profile
            if spec.cost_profile is None: _fail()
            _validate_profile(spec.cost_profile)
        if spec.strategy_id=='ict' and any(v.parameters.get('clock_mode') not in ('native_input_parity','historical_verified') for v in spec.variants):
            raise ResearchError('explicit_clock_mode_required')
        if not spec.code_baseline.source_manifest or not spec.code_baseline.approval_reference.strip(): _fail()
    result['spec'] = spec
    return result
