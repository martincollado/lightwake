# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
"""Lightwake Enterprise edition (ADR-046). Commercial licence: see ee/LICENSE.

Registered by the base through the `lightwake.extensions` entry point. Without a valid signed
licence `register` changes nothing and the instance stays Community, with a warning in the log.
"""

import os

import structlog

from lightwake_domain.extensions import Extensions
from lightwake_domain.extensions.community import SingleWorkspaceProvisioning
from lightwake_ee.audit import ENV_JSONL, ENV_WEBHOOK_URL, ExportingAuditSink
from lightwake_ee.auth import EnterpriseAuthProviders
from lightwake_ee.edition import EnterpriseEdition, LicenseEntitlements
from lightwake_ee.license import FEATURE_AUDIT_EXPORT, FEATURE_SCIM, load_license

__all__ = ["register"]

_log = structlog.get_logger("lightwake.ee")


def register(ext: Extensions) -> None:
    status = load_license()
    if not status.valid or status.license is None:
        return
    edition = EnterpriseEdition(status.license)
    ext.edition = edition
    ext.entitlements = LicenseEntitlements(status.license)
    ext.auth_providers = EnterpriseAuthProviders(status.license)
    if FEATURE_AUDIT_EXPORT in status.license.features:
        ext.audit = ExportingAuditSink.from_environ(os.environ)
    elif os.environ.get(ENV_JSONL) or os.environ.get(ENV_WEBHOOK_URL):
        _log.warning(
            "audit export is configured but the licence has no audit_export feature: not exporting"
        )
    if FEATURE_SCIM in status.license.features:
        from lightwake_ee.scim import build_router

        ext.api_routers.append(build_router)
    # Community's provisioning already reads `max_workspaces` from the edition it is given.
    ext.provisioning = SingleWorkspaceProvisioning(edition)
