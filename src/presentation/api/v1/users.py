from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends

from src.application.dtos.user_dtos import CreateUserRequest, UserResponse
from src.application.use_cases import CreateUser
from src.container import Container
from src.presentation.api.v1.limits import limit_signups

router = APIRouter(prefix="/users", tags=["Users"])


@router.post("", dependencies=[Depends(limit_signups)])
@inject
async def create_user(
    request: CreateUserRequest, usecase: CreateUser = Depends(Provide[Container.create_user])
) -> UserResponse:
    return await usecase.execute(request)
