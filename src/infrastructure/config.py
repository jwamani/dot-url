from typing import Literal

from pydantic import Field, PositiveInt, SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    db_url: str
    redis_url: str = "redis://localhost:6379/0"
    # Metrics have no login. Only widen this where the network keeps strangers out.
    metrics_host: str = "127.0.0.1"
    metrics_port: int = 9464
    worker_metrics_port: int = 9466
    # Without it, clicks are stored without any trace of the visitor's address.
    ip_hash_key: SecretStr | None = None

    # Where to send traces, such as http://localhost:4318, and how many of them: 0.01 is 1%.
    traces_url: str = ""
    traces_share: float = Field(default=0.01, ge=0, le=1)
    # The worker deletes clicks older than this. The totals of the links keep them.
    click_retention_months: PositiveInt = 12
    # For each address (signups) and each user (everything that needs a key).
    signups_per_hour: PositiveInt = 10
    api_calls_per_minute: PositiveInt = 120

    environment: Literal["development", "production"] = "development"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}

    @property
    def ip_hash_key_value(self) -> str | None:
        return self.ip_hash_key.get_secret_value() if self.ip_hash_key else None
