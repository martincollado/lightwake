# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
"""SCIM 2.0 user provisioning (RFC 7643 / 7644 subset) for the Enterprise edition.

Mounted by `lightwake_ee.register` through the base's `Extensions.api_routers` when the licence
grants the `scim` feature. See `ee/README.md` for what is and is not supported.
"""

from lightwake_ee.scim.api import build_router

__all__ = ["build_router"]
