from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabaseSettings(BaseSettings):
    """Enough to run migrations, which do not need a bot token."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str


class Settings(DatabaseSettings):
    bot_token: SecretStr
    # Your own RPC endpoints per chain key, e.g. {"ethereum": ["https://..."]}. Public ones are
    # used for any chain left out.
    rpc_urls: dict[str, list[str]] = {}
