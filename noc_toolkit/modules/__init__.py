"""Registro de módulos. Para adicionar um módulo novo, importe-o e inclua na lista."""
from __future__ import annotations

from .base import BaseModule
from .bgp.module import BgpHealthModule
from .ospf_mpls.module import OspfMplsHealthModule
from .system.module import SystemHealthModule
from .environment.module import EnvironmentHealthModule
from .gpon.module import GponHealthModule
from .bng.module import BngHealthModule
from .cgnat.module import CgnatHealthModule

REGISTRY: dict[str, BaseModule] = {m.name: m for m in [BgpHealthModule(), OspfMplsHealthModule(), SystemHealthModule(), EnvironmentHealthModule(), GponHealthModule(), BngHealthModule(), CgnatHealthModule()]}
