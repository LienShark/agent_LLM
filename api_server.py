"""Backend API entrypoint.

The application is assembled in `api.app`; this file stays as the stable
`python api_server.py` launcher and import target for ASGI servers.
"""

from api.app import app, create_app
from api.schemas import PlanRequest
from api.services.planning_service import build_planning_state as _build_planning_state

__all__ = ["app", "create_app", "PlanRequest", "_build_planning_state"]


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
