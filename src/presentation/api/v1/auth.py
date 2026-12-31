from typing import Annotated
from uuid import UUID

from dependency_injector.wiring import Provide, inject
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.application.use_cases import AuthenticateUser
from src.container import Container
from src.domain.exceptions.user_exceptions import InvalidApiKeyError

# auto_error is off so that a missing key gets the same error envelope as a wrong one.
_bearer = HTTPBearer(auto_error=False, description="API key returned at signup")


@inject
async def get_current_user_id(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    usecase: AuthenticateUser = Depends(Provide[Container.authenticate_user]),
) -> UUID:
    if credentials is None:
        raise InvalidApiKeyError
    return await usecase.execute(credentials.credentials)


CurrentUserId = Annotated[UUID, Depends(get_current_user_id)]
