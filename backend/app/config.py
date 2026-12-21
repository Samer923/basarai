from pydantic_settings import BaseSettings, SettingsConfigDict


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
    ADMIN_EMAILS: str = ""
    HOST: str = "127.0.0.1"
    PORT: int = 8000
    CORS_ORIGINS: str = "http://localhost:3001,http://127.0.0.1:3001,http://localhost,http://localhost:3000"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()
