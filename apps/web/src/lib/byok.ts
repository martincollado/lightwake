// SPDX-License-Identifier: AGPL-3.0-or-later
// The liability notice for bringing your own provider key (BYOK). The version is the one in
// `lightwake_domain.byok.BYOK_TERMS_VERSION`: the API refuses a key sent with any other, so when the
// text changes both change together (byok.test.ts reads the Python constant and compares).
export const BYOK_TERMS_VERSION = 'byok-2026-12-05';

/** Where the spend-cap guide lives in the help (section and article ids). */
export const BYOK_GUIDE_HREF = '/ayuda/cuenta#claves-tope-de-gasto';
