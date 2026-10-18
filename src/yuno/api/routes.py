"""Additional routers registered by later slices: `ROUTERS.append(router)`."""

from yuno.api.app import ROUTERS
from yuno.api.routes_channels import router as channels_router
from yuno.api.routes_schedules import router as schedules_router
from yuno.api.routes_workflows_meta import router as workflows_meta_router

ROUTERS.append(schedules_router)  # S9
ROUTERS.append(channels_router)  # S5
ROUTERS.append(workflows_meta_router)  # S6
