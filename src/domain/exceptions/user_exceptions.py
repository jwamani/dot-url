"""exceptions for the user"""


class UserNotFoundError(Exception):
    pass


class InvalidApiKeyError(Exception):
    pass  # 401


class EmailAlreadyExistsError(Exception):
    def __init__(self, email: str) -> None:
        self.email = email
        super().__init__(f"Email '{email}' already exists.")
