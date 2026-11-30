// SPDX-License-Identifier: AGPL-3.0-or-later
// Pure helpers for anchored findings: group the findings by the entity they point at, using the
// same key pages put in `data-entity` (`shot:1.3`, `location:Lonja`).
import { entityKeys, type Finding } from './assistantModel.ts';

/** Warnings first, then notes; the order inside each is the server's. */
export function sortFindings(findings: Finding[]): Finding[] {
  return [...findings].sort(
    (a, b) => Number(b.severity === 'warning') - Number(a.severity === 'warning'),
  );
}

export function groupByEntity(findings: Finding[]): Map<string, Finding[]> {
  const groups = new Map<string, Finding[]>();
  for (const finding of findings) {
    // One finding can anchor on several rows (`shots` names two shots).
    for (const key of finding.entity ? entityKeys(finding.entity) : []) {
      groups.set(key, [...(groups.get(key) ?? []), finding]);
    }
  }
  for (const [key, list] of groups) groups.set(key, sortFindings(list));
  return groups;
}

export const findingsForEntity = (findings: Finding[], key: string): Finding[] =>
  groupByEntity(findings).get(key) ?? [];

/**
 * The elements carrying `data-entity`, matched by comparing the attribute value (never by building
 * a selector: location names contain spaces and quotes).
 */
export function entityHosts(root: ParentNode, kind?: string): Map<string, Element> {
  const hosts = new Map<string, Element>();
  for (const el of root.querySelectorAll('[data-entity]')) {
    const value = (el as HTMLElement).dataset.entity;
    if (!value || (kind && !value.startsWith(`${kind}:`))) continue;
    hosts.set(value, el);
  }
  return hosts;
}
