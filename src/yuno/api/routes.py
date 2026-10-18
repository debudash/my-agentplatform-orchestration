"""Additional routers registered by later slices: `ROUTERS.append(router)`."""

from yuno.api.app import ROUTERS
from yuno.api.routes_schedules import router as schedules_router

ROUTERS.append(schedules_router)
