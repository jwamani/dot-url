from fastapi import APIRouter

router = APIRouter(tags=["Health"])


@router.get("/health")
async def health() -> dict[str, str]:
    """Report that this process answers requests.

    Postgres and Redis are left out on purpose: restarting the API does not repair them, and
    cached links keep working without Postgres.
    """
    return {"status": "ok"}
