import os

from pydantic_settings import BaseSettings, SettingsConfigDict

# Which dotenv file Settings reads. The test suite sets BASAR_ENV_FILE=""
# so a developer's backend/.env cannot decide what the tests see; normal
# runs leave it unset and read .env as before.
_ENV_FILE = os.environ.get("BASAR_ENV_FILE", ".env") or None


class Settings(BaseSettings):
    SUPABASE_URL: str
    SUPABASE_SECRET_KEY: str
    CLERK_ISSUER: str
    CLERK_AUTHORIZED_PARTIES: str
    # Verifies opaque (oat_...) OAuth access tokens sent by Agents to /mcp.
    # Without it only JWT access tokens are accepted.
    CLERK_SECRET_KEY: str = ""
    CLERK_API_URL: str = "https://api.clerk.com"
    # Public URL Agents connect to; published in the protected-resource metadata
    # and expected as the access token's audience.
    MCP_RESOURCE_URL: str = "http://localhost:3000/mcp"
    MCP_VERIFY_AUDIENCE: bool = True
    STORAGE_BUCKET: str = "brand-assets"
    # Videos and their first frames: bigger files and other types than brand-assets allows.
    VIDEO_STORAGE_BUCKET: str = "brand-videos"
    GOOGLE_API_URL: str = "https://generativelanguage.googleapis.com"
    # Follow the videos Google was making when the app last stopped; the tests turn it off.
    RESUME_VIDEOS_ON_STARTUP: bool = True
    ADMIN_EMAILS: str = ""
    HOST: str = "127.0.0.1"
    PORT: int = 8000
    CORS_ORIGINS: str = "http://localhost:3001,http://127.0.0.1:3001,http://localhost,http://localhost:3000"

    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()
