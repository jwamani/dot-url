from ipaddress import IPv6Address, ip_address, ip_network

from dependency_injector.wiring import Provide, inject
from fastapi import Depends, Request

from src.application.interfaces.rate_limiter import IRateLimiter, RateLimit
from src.container import Container


def network_of(address: str) -> str:
    """Return what to count an address under.

    One IPv6 customer usually gets 2^64 addresses, so counting them one by one would limit nobody.
    """
    try:
        parsed = ip_address(address)
    except ValueError:
        return address
    if not isinstance(parsed, IPv6Address):
        return address
    if parsed.ipv4_mapped is not None:
        return str(parsed.ipv4_mapped)
    return str(ip_network((parsed, 64), strict=False))


@inject
async def limit_signups(
    request: Request,
    limiter: IRateLimiter = Depends(Provide[Container.rate_limiter]),
    limit: RateLimit = Depends(Provide[Container.signup_limit]),
) -> None:
    # Everyone without a known address shares one allowance.
    await limiter.check(limit, network_of(request.client.host) if request.client else "unknown")
