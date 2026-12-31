from typing import Literal

from pydantic import SecretStr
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

    environment: Literal["development", "production"] = "development"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}

    @property
    def ip_hash_key_value(self) -> str | None:
        return self.ip_hash_key.get_secret_value() if self.ip_hash_key else None
