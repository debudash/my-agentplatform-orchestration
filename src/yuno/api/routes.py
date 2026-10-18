"""Additional routers registered by later slices: `ROUTERS.append(router)`."""

from yuno.api.app import ROUTERS
from yuno.api.routes_agents import router as agents_router
from yuno.api.routes_approvals import router as approvals_router
from yuno.api.routes_channels import router as channels_router
from yuno.api.routes_evals import router as evals_router
from yuno.api.routes_memory import router as memory_router
from yuno.api.routes_ops import router as ops_router
from yuno.api.routes_schedules import router as schedules_router
from yuno.api.routes_skills import router as skills_router
from yuno.api.routes_templates import router as templates_router

ROUTERS.append(schedules_router)  # S9
ROUTERS.append(channels_router)  # S5
ROUTERS.append(approvals_router)  # S2, S7
ROUTERS.append(memory_router)  # S8
ROUTERS.append(skills_router)  # S10
ROUTERS.append(agents_router)  # S6b
ROUTERS.append(evals_router)  # S13
ROUTERS.append(templates_router)  # S11
ROUTERS.append(ops_router)  # S12
