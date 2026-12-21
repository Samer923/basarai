"""Basar's remote MCP server, served at ``/mcp`` for Agents (ADR 0001, 0002).

Layout:

- ``server.py`` builds the server and wires it into the FastAPI app.
- ``auth.py`` verifies Clerk OAuth access tokens.
- ``context.py`` gives tools the signed-in User (``current_user_id()``), the
  Supabase client (``service_client()``) and the error result shape.
- ``tools/<area>.py`` holds the tools of one area (brands, brand_kits,
  generations, ...). Every module there that defines ``register(server)`` is
  picked up automatically, so adding an area touches no shared file.

Adding a tool:

1. In ``tools/<area>.py`` define ``register(server: MCPServer)`` and, inside it,
   decorate the tool function with ``@server.tool(annotations=ToolAnnotations(...))``.
   Mark read-only tools ``read_only_hint=True`` and destructive ones
   ``destructive_hint=True``. The docstring is the description the Agent reads.
2. Keep the tool thin: call ``current_user_id()`` and a service in
   ``app/services/`` and return a Pydantic model (it becomes the structured
   output). Let a ``ServiceError`` propagate: ``BasarMCPServer`` (server.py)
   turns it, bad arguments (VALIDATION_ERROR) and crashes (INTERNAL_ERROR) into
   error results with a request id, and logs every call. Type ids as ``UUID``
   and fixed choices as Enums so bad values are refused before the tool runs.
   Plain (sync) functions are fine: the SDK runs them in a worker thread.
3. Test it through the endpoint in ``tests/mcp/test_<area>_tools.py`` with the
   ``mcp`` and ``db`` fixtures from ``tests/mcp/conftest.py``.

Never expose Provider Key, Brand delete, logo or admin operations.
"""
