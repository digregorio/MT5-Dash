"""Explicit lazy factories; never discover/import the operational registry."""
from importlib import import_module

from .contracts import ResearchError


def _ict():
    return import_module('services.research.adapters.ict').ICTAdapter()


def _dst():
    return import_module('services.research.adapters.dst').DSTAdapter()


class AdapterRegistry:
    def __init__(self):
        self._factories = {}
        self._resources = {}

    def register(self,strategy_id,factory,*,resources=()):
        if not isinstance(strategy_id,str) or not strategy_id or not callable(factory):
            raise ResearchError('invalid_adapter_registration')
        if strategy_id in self._factories:
            raise ResearchError('duplicate_strategy',strategy_id)
        self._factories[strategy_id] = factory
        self._resources[strategy_id] = tuple(resources)

    def resources(self,strategy_id):
        self.factory(strategy_id)  # Preserve the unknown-strategy contract.
        return self._resources[strategy_id]

    def factory(self,strategy_id):
        try:
            return self._factories[strategy_id]
        except KeyError as exc:
            raise ResearchError('unknown_strategy',strategy_id) from exc

    def create(self,strategy_id):
        instance = self.factory(strategy_id)()
        if getattr(instance,'strategy_id',None) != strategy_id:
            raise ResearchError('adapter_identity_mismatch')
        if any(not callable(getattr(instance,n,None)) for n in ('run','requirements','implementation_files')):
            raise ResearchError('invalid_adapter_contract')
        return instance


def default_registry():
    registry = AdapterRegistry()
    registry.register('dst',_dst)
    registry.register('ict',_ict)
    return registry
