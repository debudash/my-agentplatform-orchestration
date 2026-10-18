"""Additional routers registered by later slices: `ROUTERS.append(router)`."""

from yuno.api.app import ROUTERS
from yuno.api.routes_channels import router as channels_router

ROUTERS.append(channels_router)  # S5
