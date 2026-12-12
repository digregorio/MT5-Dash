"""Conservative approved-source identity, separate from runtime file locations.

The baseline approves a superset, not HEAD-only identity or a minimal import
closure. Rehash every approved source; statically inspect even conditional local
imports and check actually loaded local modules again at verification time.
"""
import ast
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
import hashlib
from importlib import metadata, resources as package_resources
from importlib.util import source_from_cache
import json
import os
from pathlib import Path, PurePosixPath
import platform
import sys
import zoneinfo

from .contracts import CodeFingerprint, ResearchError, fingerprint, to_jsonable
from .hash_basis import classify_file_hash_basis, detect_hash_basis
from . import provenance

provenance.install()

_LOCATIONS = {}  # Process-local only; absolute paths NEVER enter CodeFingerprint.
_RESOURCE_SCOPE = ContextVar('research_resource_scope',default=None)
_AUDIT_INSTALLED = False
_TIMEZONE_LOCATIONS = {}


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
    bindings={}
    for statement in tree.body:
        if isinstance(statement,ast.Assign):
            for target in statement.targets:
                if isinstance(target,ast.Name):
                    bindings[target.id]=statement.value
        elif isinstance(statement,ast.AnnAssign) and isinstance(statement.target,ast.Name):
            bindings[statement.target.id]=statement.value

    def path(node,seen=()):
        # Best-effort static resolution only. Dynamic/configured paths are
        # enforced at the pure execution boundary, never evaluated here.
        if isinstance(node,ast.Constant) and isinstance(node.value,str):
            return PurePosixPath(node.value)
        if isinstance(node,ast.Name):
            if node.id=='__file__':
                return PurePosixPath(name)
            if node.id in bindings and node.id not in seen:
                return path(bindings[node.id],(*seen,node.id))
        if isinstance(node,ast.Attribute) and node.attr=='parent':
            value=path(node.value,seen)
            return value.parent if value is not None else None
        if isinstance(node,ast.BinOp) and isinstance(node.op,ast.Div):
            left,right=path(node.left,seen),path(node.right,seen)
            return left/right if left is not None and right is not None else None
        if isinstance(node,ast.Call):
            if isinstance(node.func,ast.Name) and node.func.id in ('Path','PurePath','PurePosixPath') and node.args:
                values=[path(arg,seen) for arg in node.args]
                return PurePosixPath(*values) if all(v is not None for v in values) else None
            if isinstance(node.func,ast.Attribute):
                value=path(node.func.value,seen)
                args=[path(arg,seen) for arg in node.args]
                if value is not None and all(a is not None for a in args):
                    if node.func.attr=='with_name' and len(args)==1:
                        try:
                            return value.with_name(str(args[0]))
                        except ValueError:
                            return None
                    if node.func.attr=='joinpath':
                        return value.joinpath(*args)
        return None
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
                arg = node.args[0] if isinstance(fn,ast.Name) and node.args else fn.value if isinstance(fn,ast.Attribute) else None
                value=path(arg)
                if value is not None:
                    reads.append(value.as_posix())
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
                    _TIMEZONE_LOCATIONS[str(Path(str(item)).resolve())]='tzdata:package/'+key
        walk(root)
    except (ModuleNotFoundError,FileNotFoundError):
        pass
    for i,directory in enumerate(zoneinfo.TZPATH):
        root = Path(directory)
        if root.is_dir():
            for p in sorted(root.rglob('*')):
                if p.is_file():
                    values[f'tzdata:system-{i}/'+p.relative_to(root).as_posix()] = _hash(p)
                    _TIMEZONE_LOCATIONS[str(p.resolve())]=f'tzdata:system-{i}/'+p.relative_to(root).as_posix()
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
    source_bytes = {}
    mixed_source = None
    for name in sorted(baseline.source_manifest):
        p = _source_path(name,root)
        data = p.read_bytes()
        source_bytes[name] = data
        sources[name] = hashlib.sha256(data).hexdigest()
        if classify_file_hash_basis(data) == 'mixed':
            mixed_source = name
        parsed[name] = _imports_and_resources(name,data.decode('utf-8-sig'))
    if baseline.hash_basis != '':
        if mixed_source is not None:
            raise ResearchError('incompatible_hash_basis',f'{mixed_source}: LF and CRLF occur in the same file')
        detected = detect_hash_basis(source_bytes)
        if detected != 'none' and detected != baseline.hash_basis:
            raise ResearchError('incompatible_hash_basis',f'declared {baseline.hash_basis!r}, detected {detected!r}')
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
        if p.suffix == '.py' and p.is_relative_to(root):
            name=p.relative_to(root).as_posix()
            if name not in sources:
                raise ResearchError('unfingerprinted_dependency',name)
            _verify_module(module,name,sources[name])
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


def _resource_audit(event,args):
    scope=_RESOURCE_SCOPE.get()
    if scope is None or event!='open':
        return
    root,code=scope
    filename,mode,flags=args
    if not isinstance(filename,(str,bytes,os.PathLike)):
        raise ResearchError('unfingerprinted_dependency','strategy file descriptor read')
    p=Path(os.fsdecode(filename)).resolve()
    if flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):
        raise ResearchError('unfingerprinted_dependency','strategy filesystem write')
    name=p.relative_to(root).as_posix() if p.is_relative_to(root) else None
    if name in code.sources or name in code.resources:
        return
    if _TIMEZONE_LOCATIONS.get(str(p)) in code.resources:
        return
    # Permit loader code reads, not arbitrary installed-package data reads.
    # Local bytecode is tied to its approved source (execution attestation is a
    # separate barrier). This is a reproducibility guard, not a hostile sandbox.
    frame=sys._getframe(1)
    loader=False
    for _ in range(8):
        if frame is None:
            break
        if frame.f_code.co_name=='get_data' and frame.f_globals.get('__name__')=='importlib._bootstrap_external':
            loader=True
            break
        frame=frame.f_back
    if loader and p.suffix in ('.py','.pyc','.pyd','.so'):
        if not p.is_relative_to(root):
            return
        if p.suffix=='.pyc':
            try:
                if Path(source_from_cache(str(p))).relative_to(root).as_posix() in code.sources:
                    return
            except (ValueError,NotImplementedError):
                pass
    raise ResearchError('unfingerprinted_dependency','undeclared strategy resource')


@contextmanager
def resource_guard(code):
    """Fail closed on undeclared I/O only during pure strategy calls.

    Dataset loading, capture/verification and checkpoints stay outside. The
    process-wide audit callback is inert in other contexts and after exit.
    """
    global _AUDIT_INSTALLED
    root,_=code_locations(code)
    if not _AUDIT_INSTALLED:
        sys.addaudithook(_resource_audit)
        _AUDIT_INSTALLED=True
    token=_RESOURCE_SCOPE.set((root,code))
    try:
        yield
    finally:
        _RESOURCE_SCOPE.reset(token)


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
        for module in tuple(sys.modules.values()):
            filename=getattr(module,'__file__',None)
            if filename and Path(filename).resolve()==(root/name).resolve():
                _verify_module(module,name,code.sources[name])


def _verify_module(module,name,expected_hash):
    imported=provenance.source_digest(module)
    if imported is None:
        raise ResearchError('unverifiable_implementation',name)
    if imported!=expected_hash:
        raise ResearchError('stale_implementation',name)


def run_fingerprint(spec,code):
    semantic = to_jsonable(spec)
    semantic.pop('workers',None)
    semantic.pop('memory_budget_mb',None)
    return fingerprint(['research-run-v1',semantic,code])


def job_fingerprint(spec,code,*,instrument):
    return fingerprint(['research-job-v1',run_fingerprint(spec,code),instrument])
