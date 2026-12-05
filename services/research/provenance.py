"""Import-time source evidence; no operational imports, reloads or file writes.

Install before importing local implementation modules. A controlled launcher can
load this file with spec_from_file_location('services.research.provenance', ...)
before even importing the services package. Already-loaded modules without
evidence are deliberately unverifiable, not retroactively blessed from disk.
"""
from contextvars import ContextVar
import hashlib
from pathlib import Path
import sys
from types import ModuleType
from weakref import WeakKeyDictionary

_BUSY=ContextVar('research_source_attestation_busy',default=False)
_IMPORTED=WeakKeyDictionary()
_INSTALLED=False
_PREFIXES=tuple({Path(p).resolve() for p in (sys.prefix,sys.base_prefix)})


def _observe(event,args):
    if event!='exec' or _BUSY.get():
        return
    code=args[0]
    if code.co_name!='<module>' or not code.co_filename.endswith('.py'):
        return
    token=_BUSY.set(True)
    try:
        path=Path(code.co_filename).resolve()
        if any(path.is_relative_to(prefix) for prefix in _PREFIXES):
            return
        # Bind evidence to the actual module object, not merely a filename that
        # another import/reload could overwrite while an old module stays live.
        module=None
        frame=sys._getframe(1)
        for _ in range(16):
            if frame is None:
                break
            candidate=frame.f_locals.get('module')
            if isinstance(candidate,ModuleType):
                filename=getattr(candidate,'__file__',None)
                if filename and Path(filename).resolve()==path:
                    module=candidate
                    break
            frame=frame.f_back
        if module is None:
            return
        digest=None
        try:
            source=path.read_bytes()
            compiled=compile(source,code.co_filename,'exec',dont_inherit=True,
                             optimize=sys.flags.optimize)
            if compiled==code:
                digest=hashlib.sha256(source).hexdigest()
        except (OSError,SyntaxError,ValueError):
            pass
        # Transformed/unverifiable code (including untrusted assertion rewrite
        # or stale pyc) stays unverified. Never execute a module to attest it.
        _IMPORTED[module]=(path,digest)
    finally:
        _BUSY.reset(token)


def install():
    """Record future imports; refuse to attest this bootstrap if itself stale."""
    global _INSTALLED
    if _INSTALLED:
        return
    path=Path(__file__).resolve()
    source=path.read_bytes()
    if compile(source,_BOOTSTRAP_CODE.co_filename,'exec',dont_inherit=True,
               optimize=sys.flags.optimize)!=_BOOTSTRAP_CODE:
        raise RuntimeError('unverifiable source-attestation bootstrap')
    module=sys.modules.get(__name__)
    if module is not None:
        _IMPORTED[module]=(path,hashlib.sha256(source).hexdigest())
    sys.addaudithook(_observe)
    _INSTALLED=True


def source_digest(module):
    evidence=_IMPORTED.get(module)
    if evidence is None:
        return None
    path,digest=evidence
    filename=getattr(module,'__file__',None)
    return digest if filename and Path(filename).resolve()==path else None


_BOOTSTRAP_CODE=sys._getframe().f_code

# Pytest loads this file as an early plugin, before package initializers and
# conftest. Share the same attestor with later canonical project imports.
if __name__=='provenance':
    sys.modules.setdefault('services.research.provenance',sys.modules[__name__])
    install()
