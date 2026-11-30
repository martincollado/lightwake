// SPDX-License-Identifier: AGPL-3.0-or-later
// E11 · The site's status badge in the sheet's header, repainted when a shot's reality is saved
// in the shots list below (no reload).
import { useEffect, useState } from 'react';
import type { Messages } from '../../lib/i18n/index.ts';
import type { RealityStatus } from '../../lib/types.ts';
import { RealityBadge } from '../RealityBadge.tsx';
import { SITE_REALITY_EVENT } from './SiteShots.tsx';

export default function SiteStatus({
  id,
  initial,
  enums,
}: {
  id: string;
  initial: RealityStatus;
  enums: Pick<Messages, 'enums'>['enums'];
}) {
  const [status, setStatus] = useState(initial);
  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (event as CustomEvent<{ id: string; status: RealityStatus }>).detail;
      if (detail?.id === id) setStatus(detail.status);
    };
    window.addEventListener(SITE_REALITY_EVENT, listener);
    return () => window.removeEventListener(SITE_REALITY_EVENT, listener);
  }, [id]);
  return <RealityBadge status={status} label={enums.reality[status]} />;
}
