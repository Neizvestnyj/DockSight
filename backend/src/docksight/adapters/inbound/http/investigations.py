from typing import Annotated, Final, TypedDict
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from starlette.responses import JSONResponse

from docksight.adapters.inbound.http.auth import (
    HttpAuthentication,
    Principal,
    authenticated_principal,
    cookie_principal,
)
from docksight.adapters.inbound.http.schemas import (
    ActorWorkspaceInput,
    InvestigationCreate,
    InvestigationDetail,
    InvestigationSearchInput,
    InvestigationWorkspaceInput,
    TurnInput,
    project_snapshot,
)
from docksight.adapters.inbound.http.streaming import SnapshotResponse, authorized_observation
from docksight.application.browser_sessions import BrowserPrincipal
from docksight.application.diagnostics.debug_trace import DebugPreview, fingerprint
from docksight.application.investigations.contracts import (
    AcceptedTurn,
    ActorWorkspace,
    InvestigationPage,
    InvestigationSearchPage,
    InvestigationView,
    InvestigationWorkspace,
    SavedTurn,
    TurnPage,
)
from docksight.application.investigations.runner import TurnRunner
from docksight.application.investigations.service import Investigations

_DEBUG_HEADER: Final = "X-DockSight-Debug-Trace-Key"
_NO_STORE: Final = "no-store"


def actor(request: Request) -> str:
    """Read the shared authenticated actor without accepting caller identity fields."""
    return request.state.actor


type Actor = Annotated[str, Depends(actor)]
type PageLimit = Annotated[int, Query(ge=1, le=50)]
type Cursor = Annotated[str | None, Query(min_length=1, max_length=1024)]
type IncludeContextBudget = Annotated[bool, Query(description="Include model context usage in saved turn snapshots.")]
type Browser = Annotated[BrowserPrincipal, Depends(cookie_principal)]


class DebugAvailability(TypedDict):
    """Advertise a deployment capability without exposing browser session data."""

    available: bool


def build_investigations_router(history: Investigations, runner: TurnRunner, auth: HttpAuthentication) -> APIRouter:
    """Bind actor-scoped archive operations and observation without generating on reads."""
    router = APIRouter(prefix="/api/v1", tags=["Investigations"], dependencies=[Depends(authenticated_principal)])

    @router.get("/me/workspace")
    async def workspace(actor: Actor) -> ActorWorkspace:
        """Restore acknowledged actor preferences independently of current configuration."""
        return await history.workspace(actor)

    @router.patch("/me/workspace")
    async def patch_actor(patch: ActorWorkspaceInput, actor: Actor) -> ActorWorkspace:
        """Validate and compare actor preferences before acknowledging them."""
        return await history.patch_actor_workspace(actor, patch)

    @router.post("/investigations", status_code=201)
    async def create(value: InvestigationCreate, actor: Actor) -> InvestigationView:
        """Create the exact requested UUID within the actor's configured host scope."""
        return await history.create(actor, str(value.id), value.host)

    @router.get("/investigations")
    async def listing(actor: Actor, limit: PageLimit = 10, before: Cursor = None) -> InvestigationPage:
        """Return owned activity keysets without interpreting initial page size as retention."""
        return await history.list_owned(actor, limit, before)

    @router.post("/investigations/search")
    async def search(value: InvestigationSearchInput, actor: Actor) -> InvestigationSearchPage:
        """Read matching owned archives without exposing question text in request URLs."""
        return await history.search(actor, value.q, value.limit, value.before)

    @router.get("/investigations/{investigation_id}", response_model=InvestigationDetail)
    async def detail(
        investigation_id: UUID, actor: Actor, include_context_budget: IncludeContextBudget = False
    ) -> JSONResponse:
        """Restore owned metadata, acknowledged workspace, and newest display turns."""
        saved, turns = await history.snapshot(actor, str(investigation_id))
        detail = InvestigationDetail(**saved.model_dump(), turns=turns)
        return JSONResponse(project_snapshot(detail, include_context_budget))

    @router.get("/investigations/{investigation_id}/turns", response_model=TurnPage)
    async def turns(
        investigation_id: UUID,
        actor: Actor,
        limit: PageLimit = 20,
        before: Cursor = None,
        include_context_budget: IncludeContextBudget = False,
    ) -> JSONResponse:
        """Page older owned immutable snapshots in display order."""
        saved = await history.turns(actor, str(investigation_id), limit, before)
        return JSONResponse(project_snapshot(saved, include_context_budget))

    @router.patch("/investigations/{investigation_id}/workspace")
    async def patch_workspace(
        investigation_id: UUID,
        patch: InvestigationWorkspaceInput,
        actor: Actor,
    ) -> InvestigationWorkspace:
        """Save only supplied workspace fields after optimistic revision validation."""
        return await history.patch_workspace(actor, str(investigation_id), patch)

    @router.delete("/investigations/{investigation_id}", status_code=204)
    async def delete(investigation_id: UUID, actor: Actor) -> Response:
        """Delete owned inactive history while preserving actions and execution protection."""
        await history.delete(actor, str(investigation_id))
        runner.debug.discard_archive(actor, str(investigation_id))
        return Response(status_code=204)

    @router.post("/investigations/{investigation_id}/turns", status_code=202, response_model=AcceptedTurn)
    async def submit(
        investigation_id: UUID,
        value: TurnInput,
        request: Request,
        principal: Annotated[Principal, Depends(authenticated_principal)],
        include_context_budget: IncludeContextBudget = False,
        debug_trace: Annotated[
            bool, Query(description="Capture a one-time browser debug preview for a new question.")
        ] = False,
    ) -> JSONResponse:
        """Return only after the receipt commits and its retained worker is registered."""
        browser = principal.browser
        accepted = await runner.submit(
            principal.actor,
            value.command(investigation_id),
            request.state.request_id,
            debug_session=fingerprint(browser.csrf_token) if debug_trace and browser else None,
        )
        key = accepted.debug_trace_key
        headers = {_DEBUG_HEADER: key, "Cache-Control": _NO_STORE} if key else None
        return JSONResponse(project_snapshot(accepted, include_context_budget), status_code=202, headers=headers)

    @router.get("/turns/{turn_id}", response_model=SavedTurn)
    async def turn(turn_id: UUID, actor: Actor, include_context_budget: IncludeContextBudget = False) -> JSONResponse:
        """Read the authoritative saved revision without preparing actions or generating."""
        saved = await history.archive.read_turn(actor, str(turn_id))
        return JSONResponse(project_snapshot(saved, include_context_budget))

    @router.get("/turns/{turn_id}/events", response_class=SnapshotResponse, response_model=None)
    async def observe(
        turn_id: UUID, request: Request, actor: Actor, include_context_budget: IncludeContextBudget = False
    ) -> SnapshotResponse:
        """Attach a bounded observer after checking ownership and capacity before response headers."""
        source, initial = await authorized_observation(runner, actor, str(turn_id))
        return SnapshotResponse(source, initial, auth, request, actor, include_context_budget=include_context_budget)

    @router.post("/turns/{turn_id}/cancel", response_model=SavedTurn)
    async def cancel(turn_id: UUID, actor: Actor, include_context_budget: IncludeContextBudget = False) -> JSONResponse:
        """Explicitly stop accepted work and return its persisted terminal winner."""
        saved = await runner.cancel(actor, str(turn_id))
        return JSONResponse(project_snapshot(saved, include_context_budget))

    return router


def build_model_debug_router(runner: TurnRunner) -> APIRouter:
    """Bind only first-party cookie security to the debug capability and its one-time read."""
    router = APIRouter(prefix="/api/v1", tags=["Investigations"])

    @router.get("/debug/model-trace")
    async def debug_availability(browser: Browser, response: Response) -> DebugAvailability:
        """Advertise the explicit server option only to a currently authorized browser."""
        response.headers["Cache-Control"] = _NO_STORE
        return {"available": runner.debug_available}

    @router.post("/turns/{turn_id}/debug-trace", response_model=DebugPreview)
    async def debug_preview(turn_id: UUID, request: Request, browser: Browser) -> Response:
        """Deliver a terminal preview once to the authenticated session that started it."""
        keys = request.headers.getlist(_DEBUG_HEADER)
        if len(keys) == 1:
            preview = await runner.consume_debug(browser.actor, str(turn_id), fingerprint(browser.csrf_token), keys[0])
            if preview is not None:
                return Response(
                    preview.model_dump_json(), media_type="application/json", headers={"Cache-Control": _NO_STORE}
                )
        raise HTTPException(404, "Debug preview is unavailable")

    return router
