from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from starlette.responses import JSONResponse

from docksight.adapters.inbound.http.auth import HttpAuthentication, authenticated_principal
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


def actor(request: Request) -> str:
    """Read the shared authenticated actor without accepting caller identity fields."""
    return request.state.actor


type Actor = Annotated[str, Depends(actor)]
type PageLimit = Annotated[int, Query(ge=1, le=50)]
type Cursor = Annotated[str | None, Query(min_length=1, max_length=1024)]
type IncludeContextBudget = Annotated[bool, Query(description="Include model context usage in saved turn snapshots.")]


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
        return Response(status_code=204)

    @router.post("/investigations/{investigation_id}/turns", status_code=202, response_model=AcceptedTurn)
    async def submit(
        investigation_id: UUID,
        value: TurnInput,
        request: Request,
        actor: Actor,
        include_context_budget: IncludeContextBudget = False,
    ) -> JSONResponse:
        """Return only after the receipt commits and its retained worker is registered."""
        accepted = await runner.submit(actor, value.command(investigation_id), request.state.request_id)
        return JSONResponse(project_snapshot(accepted, include_context_budget), status_code=202)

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
