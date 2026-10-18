"""ISS-003: the API commits a request's transaction before it sends the response.

Found by: S9 integration tests, where POST /schedules right after a 201 from POST /agents got
"unknown Agent", and GET after a 204 DELETE still returned the row.
"""

from fastapi.routing import APIRoute

from yuno.api.app import app, db


def _db_scopes(dependant) -> list[str | None]:  # noqa: ANN001
    found = [d.scope for d in dependant.dependencies if d.call is db]
    return found + [s for d in dependant.dependencies for s in _db_scopes(d)]


def test_iss_003_every_route_commits_before_it_answers() -> None:
    late = [f"{sorted(r.methods)} {r.path}" for r in app.routes if isinstance(r, APIRoute)
            if any(scope != "function" for scope in _db_scopes(r.dependant))]
    assert late == [], "these routes commit after the client already has the response"
