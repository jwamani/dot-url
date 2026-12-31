from typing import Annotated
from uuid import UUID

from dependency_injector.wiring import Provide, inject
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.application.interfaces.rate_limiter import IRateLimiter, RateLimit
from src.application.use_cases import AuthenticateUser
from src.container import Container
from src.domain.exceptions.user_exceptions import InvalidApiKeyError

# auto_error is off so that a missing key gets the same error envelope as a wrong one.
_bearer = HTTPBearer(auto_error=False, description="API key returned at signup")


@inject
async def get_current_user_id(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    usecase: AuthenticateUser = Depends(Provide[Container.authenticate_user]),
    limiter: IRateLimiter = Depends(Provide[Container.rate_limiter]),
    limit: RateLimit = Depends(Provide[Container.api_limit]),
) -> UUID:
    if credentials is None:
        raise InvalidApiKeyError
    user_id = await usecase.execute(credentials.credentials)
    await limiter.check(limit, str(user_id))
    return user_id


CurrentUserId = Annotated[UUID, Depends(get_current_user_id)]
