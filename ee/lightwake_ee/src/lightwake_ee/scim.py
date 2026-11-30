# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
"""SCIM 2.0 user provisioning: declared available by `EnterpriseAuthProviders`, not implemented yet.

TODO: Missing:
- the `/scim/v2` Users and Groups endpoints (RFC 7643 / 7644) behind a per-workspace bearer token,
  with ETags and filtering as Okta and Entra ID expect;
- mapping SCIM users and groups onto members and roles; deprovisioning deactivates the person
  (never deletes their work) and must free the editor seat;
- creating members through `workspaces` services so the seat limit and the audit trail still apply;
- tests against the SCIM validators of Okta / Entra ID.
"""

from typing import NoReturn

from lightwake_ee.saml import NotImplementedFeatureError


class ScimProvisioner:
    """Skeleton. Every method raises `NotImplementedFeatureError`."""

    def create_user(self, payload: dict[str, object]) -> NoReturn:
        raise NotImplementedFeatureError(
            "SCIM provisioning is licensed but not implemented yet in lightwake_ee"
        )

    def deactivate_user(self, user_id: str) -> NoReturn:
        raise NotImplementedFeatureError(
            "SCIM deprovisioning is not implemented yet in lightwake_ee"
        )
