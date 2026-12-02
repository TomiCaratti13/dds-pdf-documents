from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    MONGO_URI: str = Field(default="mongodb://mongo:27017", min_length=1)
    MONGO_DB: str = Field(default="pdflab", min_length=1)
    MONGO_COLLECTION: str = Field(default="documents", min_length=1)
    MONGO_TIMEOUT_MS: int = Field(default=5000, gt=0)

    model_config = SettingsConfigDict(env_file=".env")


settings = Settings()
