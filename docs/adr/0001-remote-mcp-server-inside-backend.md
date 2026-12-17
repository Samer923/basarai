# Agents reach Basar through a remote MCP server inside the FastAPI backend

Users want their Agents (Claude, Codex) to work with their Brands, Brand Kits and Generations. We serve an MCP endpoint from the existing FastAPI backend, reached at `/mcp` on the same host as the web app, instead of shipping a local MCP package. A remote server means users paste one URL into their Agent and install nothing, it is the only shape Claude.ai and the Claude desktop app can connect to, and running in the backend lets Agent tool calls reuse the same services, validation and per-owner checks as the web app's routes, so an Agent can never do more than its User could in the browser.

## Considered Options

- **Local stdio package (`npx`/`uvx basar-mcp`) calling the Basar API**: simpler to start, but every user must install and update it, we must publish and version it, and it cannot be used from Claude.ai or Claude desktop.
- **Separate MCP service in its own container or repo**: cleaner isolation, but it would duplicate or re-call the backend's ownership and validation logic, and break the single-container deployment.

## Consequences

- The backend needs a way to authenticate Agents that is not a browser Clerk session. That choice is still open (OAuth through Clerk vs. personal access tokens).
- Tool calls for a Generation block for up to about two minutes, as in the web app. If an Agent client cannot wait that long, a "start, then poll" pair of tools will be needed.
