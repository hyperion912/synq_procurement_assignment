from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str
    migration_database_url: str

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
    )


settings = Settings()


class AuthSettings(BaseSettings):
    alder_feed_token: SecretStr
    alder_operations_token: SecretStr
    alder_finance_token: SecretStr

    birch_feed_token: SecretStr
    birch_operations_token: SecretStr
    birch_finance_token: SecretStr

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
    )
