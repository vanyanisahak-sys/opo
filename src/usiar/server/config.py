"""Validated settings. Secrets are never given insecure production defaults."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="USIAR_", env_file=".env", extra="ignore")

    environment: str = "development"
    service_name: str = "usiar-api"
    database_url: str = "postgresql+psycopg://usiar:usiar@localhost:5432/usiar"
    redis_url: str = "redis://localhost:6379/0"
    object_store_endpoint: str = "http://localhost:9000"
    object_store_region: str = "us-east-1"
    object_store_bucket: str = "usiar-artifacts"
    object_store_access_key: SecretStr = SecretStr("minioadmin")
    object_store_secret_key: SecretStr = SecretStr("minioadmin")
    object_store_secure: bool = False
    object_store_server_side_encryption: str | None = None
    api_key_pepper: SecretStr = SecretStr("")
    metrics_token: SecretStr | None = None
    cors_origins: list[str] = Field(default_factory=list)
    request_max_bytes: int = 1_000_000
    upload_max_bytes: int = 100 * 1024 * 1024
    archive_max_files: int = 50_000
    archive_max_unpacked_bytes: int = 1024 * 1024 * 1024
    workspace_root: Path = Path("/var/lib/usiar/workspaces")
    job_timeout_seconds: int = 1800
    job_max_retries: int = 3
    rate_limit_per_minute: int = 120
    api_key_default_ttl_days: int = 90
    otel_enabled: bool = False
    otel_exporter_otlp_endpoint: str = "http://otel-collector:4318"
    log_level: str = "INFO"
    worker_metrics_port: int = 9101
    dispatcher_metrics_port: int = 9102

    @model_validator(mode="after")
    def validate_production(self):
        if self.environment.lower() == "production":
            role = self.service_name
            try:
                database_url = urlsplit(self.database_url)
                database_query = parse_qs(database_url.query, keep_blank_values=True)
                sslmodes = [value.lower() for value in database_query.get("sslmode", [])]
                postgres_tls = (
                    database_url.scheme in {"postgresql", "postgresql+psycopg", "postgresql+psycopg2"}
                    and bool(database_url.hostname)
                    and sslmodes == ["verify-full"]
                )
            except ValueError:
                postgres_tls = False
            if not postgres_tls:
                raise ValueError("production PostgreSQL connections must use a valid host and exactly one sslmode=verify-full")
            if role in {"usiar-api", "usiar-worker", "usiar-dispatcher"}:
                try:
                    redis_url = urlsplit(self.redis_url)
                    redis_query = parse_qs(redis_url.query, keep_blank_values=True)
                    cert_reqs = redis_query.get("ssl_cert_reqs", ["required"])[-1].lower()
                    check_hostname = redis_query.get("ssl_check_hostname", ["true"])[-1].lower()
                    authenticated_tls_redis = (
                        redis_url.scheme == "rediss"
                        and bool(redis_url.hostname)
                        and bool(redis_url.password)
                        and cert_reqs == "required"
                        and check_hostname not in {"0", "false", "no", "off"}
                    )
                except ValueError:
                    authenticated_tls_redis = False
                if not authenticated_tls_redis:
                    raise ValueError(
                        "production Redis must use authenticated rediss:// with certificate and hostname verification enabled"
                    )
            if role == "usiar-api":
                pepper = self.api_key_pepper.get_secret_value()
                if len(pepper.encode()) < 32:
                    raise ValueError("USIAR_API_KEY_PEPPER must contain at least 32 bytes for the API")
                if self.metrics_token is None or len(self.metrics_token.get_secret_value().encode()) < 32:
                    raise ValueError("production API requires a 32-byte metrics bearer token")
            if role in {"usiar-api", "usiar-worker"}:
                if self.object_store_access_key.get_secret_value() in {"minioadmin", ""}:
                    raise ValueError("production object-store credentials must be changed")
                if self.object_store_secret_key.get_secret_value() in {"minioadmin", ""}:
                    raise ValueError("production object-store credentials must be changed")
                if not self.object_store_secure or not self.object_store_endpoint.startswith("https://"):
                    raise ValueError("production object storage must use HTTPS")
                if self.object_store_server_side_encryption not in {"AES256", "aws:kms"}:
                    raise ValueError("production requires AES256 or KMS server-side object encryption")
            if role == "usiar-operator" and len(self.api_key_pepper.get_secret_value().encode()) < 32:
                raise ValueError("operator key provisioning requires the API key pepper")
        if self.request_max_bytes < 1024 or self.upload_max_bytes < self.request_max_bytes:
            raise ValueError("request/upload size limits are inconsistent")
        if not 1 <= self.rate_limit_per_minute <= 100_000:
            raise ValueError("rate limit is outside safe bounds")
        if not 1 <= self.job_timeout_seconds <= 86400:
            raise ValueError("job timeout must be between 1 and 86400 seconds")
        if not 0 <= self.job_max_retries <= 10:
            raise ValueError("job retry count must be between 0 and 10")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
