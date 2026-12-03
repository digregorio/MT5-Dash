"""Launch a clean attested child: package imports precede a -m entrypoint."""
from pathlib import Path
import subprocess
import sys


def launch():
    root = str(Path(__file__).resolve().parents[2])
    bootstrap = '''
import importlib.util
from pathlib import Path
import sys
root = Path(ROOT_VALUE)
sys.path.insert(0,str(root))
name = 'services.research.provenance'
module = sys.modules.get(name)
if module is None:
    spec = importlib.util.spec_from_file_location(name,root/'services/research/provenance.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
module.install()
from services.research.cli import main
raise SystemExit(main(sys.argv[1:]))
'''.replace('ROOT_VALUE',repr(root))
    return subprocess.call([sys.executable,'-B','-c',bootstrap,*sys.argv[1:]])


if __name__=='__main__':
    raise SystemExit(launch())
