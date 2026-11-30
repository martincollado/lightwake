# SPDX-License-Identifier: AGPL-3.0-or-later
"""OAuth 2.1 authorization server for the MCP connector, hosted by the MCP app (ADR-006).

Hosted here and not in the API because the MCP server is the resource server: claude.ai finds the
authorization server from the MCP origin, the access token is only ever validated here, and the
session cookie reaches both because the reverse proxy serves everything on one origin.
"""
