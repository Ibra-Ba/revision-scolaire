"""Security configuration loaded from environment variables."""

import os


class SecuritySettings:
    def __init__(self) -> None:
        jwt_secret_key = os.getenv("JWT_SECRET_KEY")
        if not jwt_secret_key:
            raise RuntimeError("JWT_SECRET_KEY must be defined in the environment.")

        self.jwt_secret_key = jwt_secret_key
        self.jwt_algorithm = os.getenv("JWT_ALGORITHM", "HS256")
        self.jwt_access_token_expire_minutes = int(
            os.getenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "30")
        )


security_settings = SecuritySettings()