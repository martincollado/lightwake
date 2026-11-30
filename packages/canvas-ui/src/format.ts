// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Messages } from "./i18n/messages";
import type { NodeContent, ShotData } from "./types";

/** 72.5 -> "1:12" */
export function formatTime(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function formatRange(start: number | null, end: number | null): string | null {
  if (start == null) return null;
  return end == null ? formatTime(start) : `${formatTime(start)}-${formatTime(end)}`;
}

/** The photo-only line of a shot card: "Portrait · 5 takes · Instagram story 9:16" (unset parts are left out). */
export function photoLine(
  shot: Pick<ShotData, "orientation" | "takes_target" | "delivery_target" | "delivery">,
  photo: Messages["photo"],
): string {
  const target = shot.delivery_target ? photo[shot.delivery_target] : "";
  const parts = [
    shot.orientation ? photo[shot.orientation] : "",
    shot.takes_target ? photo.takes.replace("{n}", String(shot.takes_target)) : "",
    [target, shot.delivery ?? ""].filter(Boolean).join(" "),
  ];
  return parts.filter(Boolean).join(" · ");
}

export function formatCost(value: number, locale: string, currency = "USD"): string {
  return new Intl.NumberFormat(locale, { style: "currency", currency }).format(value);
}

export function asText(content: NodeContent): string {
  return typeof content === "string" ? content : "";
}

export function asRecord(content: NodeContent): Record<string, unknown> {
  return content !== null && typeof content === "object" ? content : {};
}

export function str(value: unknown): string | undefined {
  return typeof value === "string" ? value : undefined;
}
