import os

import pytest
from fastapi.testclient import TestClient

# Ignore the developer's backend/.env. Settings would otherwise read it for
# every value not pinned below, which made results depend on whose machine
# the suite ran on -- a local MCP_RESOURCE_URL of :3001 failed a test that
# asserts the :3000 default. Must be set before app.config is imported.
os.environ["BASAR_ENV_FILE"] = ""

# No database to resume videos from when the app starts under TestClient.
os.environ["RESUME_VIDEOS_ON_STARTUP"] = "false"

# Set required env vars before importing the app
os.environ.setdefault("SUPABASE_URL", "http://127.0.0.1:54321")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key")
os.environ.setdefault("CLERK_ISSUER", "https://clerk.example.com")
os.environ.setdefault(
    "CLERK_AUTHORIZED_PARTIES",
    "http://localhost:3000,http://localhost:3001",
)

from app.main import app


@pytest.fixture
def client():
    return TestClient(app)
