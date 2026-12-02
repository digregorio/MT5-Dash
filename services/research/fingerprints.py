"""Conservative approved-source identity, separate from runtime file locations.

The baseline approves a superset, not HEAD-only identity or a minimal import
closure. Rehash every approved source; statically inspect even conditional local
imports and check actually loaded local modules again at verification time.
"""
import ast
from functools import lru_cache
import hashlib
from importlib import metadata, resources as package_resources
import json
import os
from pathlib import Path, PurePosixPath
import platform
import sys
import zoneinfo

from .contracts import CodeFingerprint, ResearchError, fingerprint, to_jsonable

_LOCATIONS = {}  # Process-local only; absolute paths NEVER enter CodeFingerprint.


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _relative(path,root):
    try:
        return Path(path).resolve().relative_to(root).as_posix()
    except (ValueError,OSError) as exc:
        raise ResearchError('unsafe_code_path') from exc


def _source_path(name,root):
    parts = PurePosixPath(name)
    if (not isinstance(name,str) or '\\' in name or ':' in name or parts.is_absolute()
            or '..' in parts.parts or not parts.parts or any(p.startswith('.env') for p in parts.parts)
            or parts.suffix != '.py'):
        raise ResearchError('unsafe_code_path')
    p = root.joinpath(*parts.parts)
    if _relative(p,root) != name or p.is_symlink():
        raise ResearchError('unsafe_code_path')
    if not p.is_file():
        raise ResearchError('unfingerprinted_dependency',name)
    return p


@lru_cache(maxsize=4096)
def _imports_and_resources(name,source):
    try:
        tree = ast.parse(source,filename=name)
    except (SyntaxError,ValueError):
        # Superset can include non-imported historical scripts. Their bytes are
        # still hashed; importing them would independently fail before replay.
        return (),()
    imports, reads = [],[]
    package = PurePosixPath(name).parent.parts
    for node in ast.walk(tree):
        if isinstance(node,ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node,ast.ImportFrom):
            prefix = package[:len(package)-node.level+1] if node.level else ()
            module = '.'.join((*prefix,*((node.module or '').split('.') if node.module else ())))
            if module:
                imports.append(module)
            imports.extend('.'.join(filter(None,(module,alias.name))) for alias in node.names if alias.name != '*')
        elif isinstance(node,ast.Call):
            fn = node.func
            method = fn.attr if isinstance(fn,ast.Attribute) else fn.id if isinstance(fn,ast.Name) else ''
            if method in ('import_module','__import__') and node.args and isinstance(node.args[0],ast.Constant) and isinstance(node.args[0].value,str):
                imports.append(node.args[0].value)
            if method in ('open','read_text','read_bytes'):
                arg = node.args[0] if method == 'open' and node.args else None
                if isinstance(fn,ast.Attribute) and isinstance(fn.value,ast.Call) and fn.value.args:
                    arg = fn.value.args[0]
                if isinstance(arg,ast.Constant) and isinstance(arg.value,str):
                    reads.append(arg.value)
    return tuple(imports),tuple(reads)


def _local_paths(module,parent,inventory):
    if not module or module.startswith('.'):
        return ()
    parts = module.split('.')
    found = set()
    for base in ('',parent):
        for n in range(1,len(parts)+1):
            partial = (base+'/' if base else '')+'/'.join(parts[:n])
            for name in (partial+'.py',partial+'/__init__.py'):
                if name in inventory:
                    found.add(name)
    return found


def _timezone_hashes():
    # Fingerprint zone content, not machine-specific TZPATH strings.
    values = {}
    try:
        root = package_resources.files('tzdata').joinpath('zoneinfo')
        def walk(node,prefix=''):
            for item in sorted(node.iterdir(),key=lambda p:p.name):
                key = prefix+item.name
                if item.is_dir():
                    if item.name != '__pycache__':
                        walk(item,key+'/')
                elif not item.name.endswith(('.py','.pyc')):
                    values['tzdata:package/'+key] = hashlib.sha256(item.read_bytes()).hexdigest()
        walk(root)
    except (ModuleNotFoundError,FileNotFoundError):
        pass
    for i,directory in enumerate(zoneinfo.TZPATH):
        root = Path(directory)
        if root.is_dir():
            for p in sorted(root.rglob('*')):
                if p.is_file():
                    values[f'tzdata:system-{i}/'+p.relative_to(root).as_posix()] = _hash(p)
    if not values:
        raise ResearchError('missing_timezone_resources')
    return values


def capture_code(baseline,*,repository,resources=()):
    root = Path(repository).resolve()
    sources,resource_hashes = {},{}
    declared = set()
    for item in resources:
        p = Path(item)
        if not p.is_absolute():
            p = root/p
        name = _relative(p,root)
        if p.is_symlink() or any(part.startswith('.env') and part != '.env.example' for part in PurePosixPath(name).parts) or not p.is_file():
            raise ResearchError('unsafe_code_path')
        resource_hashes[name] = _hash(p)
        declared.add(name)
    parsed = {}
    for name in sorted(baseline.source_manifest):
        p = _source_path(name,root)
        sources[name] = _hash(p)
        parsed[name] = _imports_and_resources(name,p.read_text(encoding='utf-8-sig'))
    # Fresh per capture: new/shadowing local dependencies must still be detected.
    # One directory inventory replaces tens of thousands of repeated path stats.
    inventory=set()
    for directory,dirs,files in os.walk(root,followlinks=False):
        dirs[:]=[d for d in dirs if d not in ('.git','__pycache__')]
        for filename in files:
            if filename.endswith('.py'):
                inventory.add((Path(directory)/filename).relative_to(root).as_posix())
    resolved={}
    for name,(imports,reads) in parsed.items():
        for module in imports:
            parent=name.rpartition('/')[0]
            key=(module,parent)
            if key not in resolved:
                resolved[key]=_local_paths(module,parent,inventory)
            for local in resolved[key]:
                if local not in sources:
                    raise ResearchError('unfingerprinted_dependency',local)
        for resource in reads:
            p = root/resource
            if p.is_file() and p.suffix != '.py' and _relative(p,root) not in declared:
                raise ResearchError('unfingerprinted_dependency','resource: '+resource)
    for module_name,module in tuple(sys.modules.items()):
        filename = getattr(module,'__file__',None)
        if module_name == '__main__' or module is sys.modules.get('__main__') or not filename:
            continue
        p = Path(filename).resolve()
        if p.suffix == '.py' and p.is_relative_to(root) and p.relative_to(root).as_posix() not in sources:
            raise ResearchError('unfingerprinted_dependency',p.relative_to(root).as_posix())
    deps = {str(d.metadata['Name']).lower().replace('_','-'):d.version for d in metadata.distributions() if d.metadata['Name']}
    resource_hashes.update(_timezone_hashes())
    code = CodeFingerprint(baseline,sources,deps,resource_hashes,platform.python_version()+' '+platform.python_implementation())
    _LOCATIONS[fingerprint(code)] = (root,tuple(resources))
    return code


def code_locations(expected):
    try:
        return _LOCATIONS[fingerprint(expected)]
    except KeyError as exc:
        raise ResearchError('unregistered_code_fingerprint','capture code in this process before verification') from exc


def verify_code(expected):
    root, resources = code_locations(expected)
    try:
        actual = capture_code(expected.baseline,repository=root,resources=resources)
        if actual != expected:
            raise ResearchError('code_changed_during_run')
    except ResearchError as exc:
        raise ResearchError('code_changed_during_run',details={'cause':exc.code}) from exc


def verify_implementation(code,files):
    root,_ = code_locations(code)
    for path in files:
        name = _relative(path,root)
        if name not in code.sources or _hash(root/name) != code.sources[name]:
            raise ResearchError('unfingerprinted_dependency',name)


def run_fingerprint(spec,code):
    semantic = to_jsonable(spec)
    semantic.pop('workers',None)
    semantic.pop('memory_budget_mb',None)
    return fingerprint(['research-run-v1',semantic,code])


def job_fingerprint(spec,code,*,instrument):
    return fingerprint(['research-job-v1',run_fingerprint(spec,code),instrument])
