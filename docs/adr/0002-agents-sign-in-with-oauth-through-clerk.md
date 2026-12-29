# Agents sign in with OAuth through Clerk

An Agent must prove which User it acts for, and the backend so far only accepts Clerk session tokens issued to the browser. We use OAuth with Clerk as the authorization server: the User pastes the Basar MCP URL into their Agent, a Clerk sign-in and consent page opens, and the Agent receives an OAuth access token that the backend verifies and maps to the same profile as the web session. This is what the MCP authorization spec prescribes, it is the only option Claude.ai and the Claude desktop app support for remote servers, and Clerk already owns our identities, so Basar stores no tokens of its own.

## Considered Options

- **Personal access tokens created in Basar settings**: simpler to build, but needs our own token table, hashing, creation and revocation pages, and does not work in Claude.ai or Claude desktop.
- **Reusing browser session tokens**: they are short-lived, tied to browser origins through `azp`, and would have to be copied by hand.

## Consequences

- The backend verifies a second kind of Clerk token (OAuth access tokens) next to session tokens. The session-token checks (`azp` in `CLERK_AUTHORIZED_PARTIES`, the custom `email` claim) do not apply to it, so the Agent's identity comes from the token's subject only.
- JWT access tokens are told apart from session tokens by their `typ` (`at+jwt`), or, without it, by naming an OAuth client and carrying no session id. Unlike session tokens they need no `nbf` claim (RFC 9068 does not require it).
- Clerk must allow Agents to register themselves as OAuth clients (dynamic client registration), and the MCP endpoint must publish its protected-resource metadata pointing at Clerk.
- Revoking an **Agent Connection** means revoking its OAuth grant in Clerk. It takes effect on the next request only with opaque access tokens, which the backend checks with Clerk each time; a JWT access token keeps working until it expires.
