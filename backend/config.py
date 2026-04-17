from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_database: str = "escrow_os"
    mongodb_collection: str = "chunks"
    vector_index_name: str = "chunk_vector_index"
    vector_dimensions: int = 1024
    top_k: int = 20
    rerank_top_n: int = 5
    use_atlas_vector_search: bool = False

    voyage_api_key: str = ""

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "mistral-nemo"
    ollama_extraction_model: str = "mistral-nemo"

    # MVP: HS256 with shared secret (see spec §7.1, Appendix A); env: JWT_SECRET
    jwt_secret: str = ""
    jwt_access_token_expire_minutes: int = 60
    jwt_refresh_token_expire_days: int = 7
    jwt_algorithm_hs256: str = "HS256"

    upload_dir: Path = Path("./uploads")

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"


@lru_cache
def get_settings() -> Settings:
    return Settings()
