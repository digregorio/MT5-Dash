"""Importable pure adapter using an explicitly declared resource."""
from pathlib import Path

from services.research.contracts import AdapterResult


class ResourceAdapter:
    strategy_id='fixture'
    version='1'

    def requirements(self,config):
        from services.research.contracts import DataRequirements
        return DataRequirements(('M15',),(),{'M15':0},0,0,('main',))

    def implementation_files(self):
        return (Path(__file__),)

    def run(self,data,config):
        value=Path(config['resource']).read_text(encoding='utf-8')
        return AdapterResult((),{'resource_value':value},{},())
