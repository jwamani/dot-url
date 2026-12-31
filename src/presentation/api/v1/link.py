from typing import Annotated

from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import RedirectResponse

from src.application.click_recorder import Visitor
from src.application.dtos.link_dtos import CreateShortLinkRequest, LinkPage, ShortLinkResponse
from src.application.use_cases.create_short_link import CreateShortLink
from src.application.use_cases.get_link_stats import GetLinkStats
from src.application.use_cases.list_links import ListLinks
from src.application.use_cases.resolve_short_link import ResolveShortLink
from src.container import Container
from src.presentation.api.v1.auth import CurrentUserId

router = APIRouter(tags=["Shorten"])


@router.post("/link", status_code=status.HTTP_201_CREATED)
@inject
async def create_link(
    link_request: CreateShortLinkRequest,
    user_id: CurrentUserId,
    usecase: CreateShortLink = Depends(Provide[Container.create_short_link]),
) -> ShortLinkResponse:
    return await usecase.execute(link_request, user_id)


# Before /{code}, which would match it too. Real codes have 6 characters, so none is hidden.
@router.get("/link")
@inject
async def list_links(
    user_id: CurrentUserId,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    usecase: ListLinks = Depends(Provide[Container.list_links]),
) -> LinkPage:
    return await usecase.execute(user_id, limit, cursor)


@router.get("/{code}", response_class=RedirectResponse, status_code=status.HTTP_302_FOUND)
@inject
async def redirect(
    code: str,
    request: Request,
    usecase: ResolveShortLink = Depends(Provide[Container.resolve_short_link]),
) -> RedirectResponse:
    visitor = Visitor(
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    link = await usecase.execute(code, visitor)
    return RedirectResponse(url=link.original_url, status_code=status.HTTP_302_FOUND)


@router.get("/{code}/stats")
@inject
async def get_stats(
    code: str,
    user_id: CurrentUserId,
    usecase: GetLinkStats = Depends(Provide[Container.get_link_stats]),
) -> ShortLinkResponse:
    return await usecase.execute(code, user_id)
