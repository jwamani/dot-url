from dependency_injector import containers, providers

from src.application.click_recorder import ClickRecorder
from src.application.interfaces.rate_limiter import RateLimit
from src.application.link_lookup import LinkLookup
from src.application.use_cases import (
    AuthenticateUser,
    CreateShortLink,
    CreateUser,
    GetLinkStats,
    ListLinks,
    ResolveShortLink,
)
from src.infrastructure.cache.circuit_breaker import CircuitBreaker
from src.infrastructure.cache.connection import create_redis
from src.infrastructure.cache.redis_link_cache import RedisLinkCache
from src.infrastructure.clicks.partitions import ClickPartitions
from src.infrastructure.clicks.redis_click_queue import RedisClickQueue
from src.infrastructure.config import Settings
from src.infrastructure.database.connection import (
    CONNECTIONS,
    create_engine,
    create_session_factory,
)
from src.infrastructure.database.unit_of_work import UnitOfWork
from src.infrastructure.id_generation.nanoid_gen import NanoidIdGenerator
from src.infrastructure.limits.bulkhead import Bulkhead
from src.infrastructure.limits.redis_rate_limiter import RedisRateLimiter
from src.infrastructure.observability.metrics import Metrics
from src.infrastructure.repositories.api_key_repo_impl import APIKeyGen
from src.infrastructure.security.argon2_hasher import Argon2PasswordHasher


class Container(containers.DeclarativeContainer):
    config = providers.Singleton(Settings)
    metrics = providers.Singleton(Metrics)

    # Seconds. The worker allows itself more, because nobody waits for it.
    query_timeout = providers.Object(2.0)
    engine = providers.Singleton(
        create_engine, config.provided.db_url, metrics=metrics, query_timeout=query_timeout
    )

    session_factory = providers.Singleton(create_session_factory, engine=engine)

    # The waiting line is short, so that requests stuck here leave room for cached redirects.
    database_bulkhead = providers.Singleton(
        Bulkhead, "database", metrics, running=CONNECTIONS, waiting=35, max_wait=1.0
    )
    uow = providers.Factory(
        UnitOfWork,
        session_factory=session_factory,
        metrics=metrics,
        bulkhead=database_bulkhead,
    )

    redis = providers.Singleton(create_redis, config.provided.redis_url)
    circuit_breaker = providers.Singleton(CircuitBreaker)
    link_cache = providers.Singleton(
        RedisLinkCache, redis=redis, metrics=metrics, breaker=circuit_breaker
    )
    link_lookup = providers.Singleton(LinkLookup, uow_factory=uow.provider, cache=link_cache)

    click_queue = providers.Singleton(
        RedisClickQueue, redis=redis, metrics=metrics, breaker=circuit_breaker
    )
    click_partitions = providers.Singleton(
        ClickPartitions, engine, keep_months=config.provided.click_retention_months
    )
    click_recorder = providers.Singleton(
        ClickRecorder,
        queue=click_queue,
        uow_factory=uow.provider,
        ip_hash_key=config.provided.ip_hash_key_value,
    )

    id_generator = providers.Singleton(NanoidIdGenerator)
    api_key_generator = providers.Singleton(APIKeyGen, environment=config.provided.environment)
    # Each hash uses 64 MiB and several CPU cores by design.
    hashing_bulkhead = providers.Singleton(
        Bulkhead, "password_hashing", metrics, running=1, waiting=8, max_wait=2.0
    )
    password_hasher = providers.Singleton(Argon2PasswordHasher, bulkhead=hashing_bulkhead)

    rate_limiter = providers.Singleton(
        RedisRateLimiter,
        redis=redis,
        metrics=metrics,
        breaker=circuit_breaker,
        secret=config.provided.ip_hash_key_value,
    )
    signup_limit = providers.Singleton(
        RateLimit, name="signup", allowed=config.provided.signups_per_hour, seconds=3600
    )
    api_limit = providers.Singleton(
        RateLimit, name="api", allowed=config.provided.api_calls_per_minute, seconds=60
    )

    create_short_link = providers.Factory(
        CreateShortLink,
        uow=uow,
        id_generator=id_generator,
        cache=link_cache,
    )

    resolve_short_link = providers.Factory(
        ResolveShortLink,
        lookup=link_lookup,
        recorder=click_recorder,
    )

    list_links = providers.Factory(ListLinks, uow=uow)

    get_link_stats = providers.Factory(
        GetLinkStats,
        uow=uow,
    )

    create_user = providers.Factory(
        CreateUser, uow=uow, api_key_generator=api_key_generator, password_hasher=password_hasher
    )

    authenticate_user = providers.Factory(AuthenticateUser, uow=uow, api_keys=api_key_generator)
