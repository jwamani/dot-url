import hashlib
import hmac
import os

from src.application.interfaces.api_key_gen_repository import IApiKeyGenRepository

# format sk_[environment]_[random_string]


class APIKeyGen(IApiKeyGenRepository):
    def __init__(self, environment: str) -> None:
        self._environment = environment

    def generate(self, length: int = 32) -> str:
        env = "live" if self._environment == "production" else "test"

        random_string = os.urandom(length).hex()

        return f"sk_{env}_{random_string}"

    def hash_key(self, api_key: str) -> str:
        # A fast hash is right here: keys are 256 random bits, so they cannot be guessed the
        # way passwords can, and this runs on every authenticated request.
        return hashlib.sha256(api_key.encode()).hexdigest()

    def verify_key(self, api_key: str, hashed_key: str) -> bool:
        return hmac.compare_digest(self.hash_key(api_key), hashed_key)
