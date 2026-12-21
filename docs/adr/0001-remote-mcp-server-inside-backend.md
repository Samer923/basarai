# Agents reach Basar through a remote MCP server inside the FastAPI backend

Users want their Agents (Claude, Codex) to work with their Brands, Brand Kits and Generations. We serve an MCP endpoint from the existing FastAPI backend, reached at `/mcp` on the same host as the web app, instead of shipping a local MCP package. A remote server means users paste one URL into their Agent and install nothing, it is the only shape Claude.ai and the Claude desktop app can connect to, and running in the backend lets Agent tool calls reuse the same services, validation and per-owner checks as the web app's routes, so an Agent can never do more than its User could in the browser.

## Considered Options

- **Local stdio package (`npx`/`uvx basar-mcp`) calling the Basar API**: simpler to start, but every user must install and update it, we must publish and version it, and it cannot be used from Claude.ai or Claude desktop.
- **Separate MCP service in its own container or repo**: cleaner isolation, but it would duplicate or re-call the backend's ownership and validation logic, and break the single-container deployment.

## Consequences

- The backend needs a way to authenticate Agents that is not a browser Clerk session: see ADR 0002.
- A Generation takes up to about two minutes, longer than some Agent clients wait for one tool call (Codex stops a tool after 60 seconds by default). So Generations use a "start, then fetch" pair of tools: starting one returns its id at once, and a second tool returns its status and, once it has succeeded, a preview, the public full-size URL and its metadata. The existing `pending` and `processing` statuses carry the state in between.
- Because a confused Agent can start Generations in a loop, and each one is paid for with the User's own Provider Key, a User can have at most 3 Agent Generations running at once.
