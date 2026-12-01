# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
"""`AuthProviders` of the Enterprise edition: Community's methods plus the licensed SSO ones."""

from lightwake_domain.extensions.community import CommunityAuthProviders
from lightwake_domain.extensions.protocols import SAML, SCIM
from lightwake_ee.license import FEATURE_SAML, FEATURE_SCIM, License


class EnterpriseAuthProviders:
    """Declares SAML and SCIM available when the licence grants them. SCIM is implemented
    (`lightwake_ee.scim`, mounted through `Extensions.api_routers`); `saml.SamlProvider` is still a
    skeleton that raises until implemented."""

    def __init__(self, licence: License) -> None:
        self._licence = licence

    def methods(self) -> frozenset[str]:
        extra = set()
        if FEATURE_SAML in self._licence.features:
            extra.add(SAML)
        if FEATURE_SCIM in self._licence.features:
            extra.add(SCIM)
        return CommunityAuthProviders().methods() | extra
