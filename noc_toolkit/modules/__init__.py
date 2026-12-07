"""Registro de módulos. Para adicionar um módulo novo, importe-o e inclua na lista."""
from __future__ import annotations

from .base import BaseModule
from .bgp.module import BgpHealthModule
from .ospf_mpls.module import OspfMplsHealthModule
from .system.module import SystemHealthModule

REGISTRY: dict[str, BaseModule] = {m.name: m for m in [BgpHealthModule(), OspfMplsHealthModule(), SystemHealthModule()]}
