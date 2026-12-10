"""Clean child bootstrap: only stdlib imports before source attestation."""
import importlib.util
from pathlib import Path
import sys


def main():
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    name = 'services.research.provenance'
    spec = importlib.util.spec_from_file_location(name, root/'services/research/provenance.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    module.install()
    from services.research.dashboard import main as dispatch
    return dispatch(sys.argv[1:])


if __name__ == '__main__':
    raise SystemExit(main())
