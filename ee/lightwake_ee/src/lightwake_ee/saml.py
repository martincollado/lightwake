# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
"""SAML single sign-on: declared available by `EnterpriseAuthProviders`, not implemented yet.

TODO: the web app owns sign-in
(Better Auth), so the real work is there plus a way for it to ask `get_extensions().auth_providers`
whether SAML is allowed. Missing:
- per-workspace IdP configuration (metadata URL or XML, entity id, certificate rotation);
- the Better Auth SSO plugin wiring and the ACS / metadata routes;
- attribute mapping (email, name, groups -> workspace role) and just-in-time membership that goes
  through `workspaces.resolve_member` so the editor seat check still applies;
- tests against a real IdP (Keycloak or SimpleSAMLphp).
"""

from typing import NoReturn


class NotImplementedFeatureError(NotImplementedError):
    """An announced Enterprise feature that has no implementation yet."""


class SamlProvider:
    """Skeleton. Every method raises `NotImplementedFeatureError` with what to do instead."""

    def begin_login(self, workspace_slug: str) -> NoReturn:
        raise NotImplementedFeatureError(
            "SAML login is licensed but not implemented yet in lightwake_ee; use OIDC meanwhile"
        )

    def consume_assertion(self, saml_response: str) -> NoReturn:
        raise NotImplementedFeatureError("SAML assertions cannot be consumed yet in lightwake_ee")
