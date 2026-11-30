// SPDX-License-Identifier: AGPL-3.0-or-later
import { Radio } from "lucide-react";
import { useCanvasUi } from "../context";
import { FrameImage } from "../FrameImage";
import { asRecord, formatRange } from "../format";
import { REALITY_COLOR, RealityBadge } from "../RealityBadge";
import type { CanvasNode, ShootStatus, ShotSummary, ViewContent } from "../types";
import { Handles, MonoLabel, NodeShell, type RjNodeProps } from "./shell";

function Mini({ shot }: { shot: ShotSummary }) {
  const { getAssetUrl } = useCanvasUi();
  return (
    <div
      data-testid="view-shot"
      className="w-[120px] shrink-0 overflow-hidden rounded-[var(--radius-sm)] border border-[var(--border)] bg-[var(--surface-2)]"
    >
      <div className="relative aspect-video">
        <FrameImage
          src={shot.frame_asset ? getAssetUrl(shot.frame_asset, 320) : null}
          code={shot.code}
          draggable={false}
        />
        <span className="absolute top-1 left-1 rounded-[4px] bg-[#0A0A0ACC] px-1 font-[family-name:var(--font-mono)] text-[10px] text-[#FAFAFA]">
          {shot.code}
        </span>
      </div>
      <div className="h-[3px]" style={{ background: REALITY_COLOR[shot.reality] }} />
      <p className="line-clamp-2 px-1.5 py-1 text-[10px] leading-tight">{shot.what}</p>
    </div>
  );
}

function Storyboard({ shots }: { shots: ShotSummary[] }) {
  const { messages } = useCanvasUi();
  if (shots.length === 0) return <MonoLabel>{messages.view.noShots}</MonoLabel>;
  return (
    <div className="nowheel flex gap-2 overflow-x-auto pb-1">
      {shots.map((s) => (
        <Mini key={s.code} shot={s} />
      ))}
    </div>
  );
}

const COLUMNS: ShootStatus[] = ["pending", "shot", "discarded"];

function Board({ shots }: { shots: (ShotSummary & { shoot_status: ShootStatus })[] }) {
  const { messages } = useCanvasUi();
  const title: Record<ShootStatus, string> = {
    pending: messages.view.pending,
    shot: messages.view.shot,
    discarded: messages.view.discarded,
  };
  return (
    <div className="grid grid-cols-3 gap-2">
      {COLUMNS.map((status) => {
        const items = shots.filter((s) => s.shoot_status === status);
        return (
          <div
            key={status}
            data-testid={`board-col-${status}`}
            className="rounded-[var(--radius-sm)] bg-[var(--surface-2)] p-2"
          >
            <MonoLabel>
              {title[status]} · {items.length}
            </MonoLabel>
            <ul className="mt-2 space-y-1.5">
              {items.map((s) => (
                <li
                  key={s.code}
                  className="flex items-center gap-1.5 rounded-[4px] border border-[var(--border)] bg-[var(--surface)] px-1.5 py-1 text-[11px]"
                >
                  <span
                    className="h-3 w-[3px] shrink-0 rounded"
                    style={{ background: REALITY_COLOR[s.reality] }}
                  />
                  <span className="font-[family-name:var(--font-mono)] text-[10px]">{s.code}</span>
                  <span className="truncate">{s.what}</span>
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </div>
  );
}

function Compare({
  locations,
}: {
  locations: Extract<ViewContent, { view: "compare" }>["locations"];
}) {
  const { messages, getAssetUrl } = useCanvasUi();
  return (
    <div className="flex gap-2">
      {locations.map((l) => (
        <div
          key={l.name}
          className="min-w-0 flex-1 overflow-hidden rounded-[var(--radius-sm)] border border-[var(--border)] bg-[var(--surface-2)]"
        >
          {l.photo_asset && (
            <img
              src={getAssetUrl(l.photo_asset, 320)}
              alt=""
              draggable={false}
              className="h-16 w-full object-cover"
            />
          )}
          <div className="space-y-1.5 p-2">
            <div className="truncate text-[12px] font-medium">{l.name}</div>
            <RealityBadge reality={l.reality} />
            {l.sun && (
              <div className="font-[family-name:var(--font-mono)] text-[10px] text-[var(--fg-muted)]">
                {messages.view.sun}: {l.sun}
              </div>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}

function CallSheet({ rows }: { rows: Extract<ViewContent, { view: "callsheet" }>["rows"] }) {
  const { messages } = useCanvasUi();
  const th = "px-2 py-1 text-left font-normal";
  return (
    <table className="w-full border-collapse text-[11px]">
      <thead className="font-[family-name:var(--font-mono)] text-[10px] uppercase tracking-[1.5px] text-[var(--fg-muted)]">
        <tr>
          <th className={th}>{messages.view.time}</th>
          <th className={th}>{messages.view.code}</th>
          <th className={th}>{messages.view.place}</th>
          <th className={th}>{messages.view.sun}</th>
          <th className={th}>{messages.view.permitCol}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={`${r.time}-${r.code}`} className="border-t border-[var(--border)]">
            <td className="px-2 py-1 font-[family-name:var(--font-mono)] tabular-nums">{r.time}</td>
            <td className="px-2 py-1 font-[family-name:var(--font-mono)]">{r.code}</td>
            <td className="px-2 py-1">{r.place}</td>
            <td className="px-2 py-1 font-[family-name:var(--font-mono)]">{r.sun ?? ""}</td>
            <td className="px-2 py-1">{r.permit ?? ""}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const BRIEF_POINTS = 3;

function Brief({ content }: { content: Extract<ViewContent, { view: "brief" }> }) {
  const { messages } = useCanvasUi();
  const m = messages.view;
  const label =
    "font-[family-name:var(--font-mono)] text-[10px] uppercase tracking-[1.5px] text-[var(--fg-muted)]";
  if (content.empty) return <p className="text-[12px] text-[var(--fg-muted)]">{m.briefEmpty}</p>;
  const who = content.self_initiated ? m.briefOwn : content.client;
  return (
    <div className="space-y-2.5 text-[12px] leading-snug">
      {who && <p className="text-[13px] font-medium">{who}</p>}
      {content.objective && (
        <div>
          <p className={label}>{m.briefObjective}</p>
          <p className="line-clamp-3">{content.objective}</p>
        </div>
      )}
      {content.key_points && content.key_points.length > 0 && (
        <div>
          <p className={label}>{m.briefKeyPoints}</p>
          <ul className="list-disc pl-4">
            {content.key_points.slice(0, BRIEF_POINTS).map((p) => (
              <li key={p} className="line-clamp-2">
                {p}
              </li>
            ))}
          </ul>
        </div>
      )}
      {content.deliverables && content.deliverables.length > 0 && (
        <div>
          <p className={label}>{m.briefDeliverables}</p>
          <ul className="mt-1 flex flex-wrap gap-1.5">
            {content.deliverables.map((d) => (
              <li
                key={d}
                className="rounded-full border border-[var(--border)] px-2 py-0.5 font-[family-name:var(--font-mono)] text-[10px]"
              >
                {d}
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex items-center justify-between gap-2 border-t border-[var(--border)] pt-2">
        {content.href ? (
          <a
            href={content.href}
            className="nodrag text-[12px] font-medium underline underline-offset-2 focus-visible:outline focus-visible:outline-2"
          >
            {m.briefOpen}
          </a>
        ) : (
          <span />
        )}
        {content.edited && (
          <span className="font-[family-name:var(--font-mono)] text-[10px] text-[var(--fg-muted)]">
            {m.briefEdited.replace("{when}", content.edited)}
          </span>
        )}
      </div>
    </div>
  );
}

function isViewContent(c: Record<string, unknown>): c is ViewContent & Record<string, unknown> {
  return ["storyboard", "board", "compare", "callsheet", "brief"].includes(c.view as string);
}

/** Live views paint project data passed in `content`; they never copy or edit domain rows. */
export function LiveViewView({ node, selected }: { node: CanvasNode; selected?: boolean }) {
  const { messages } = useCanvasUi();
  const raw = asRecord(node.content);
  if (!isViewContent(raw)) return null;
  const heading = raw.title ?? messages.view[raw.view];
  return (
    <NodeShell
      proposal={node.proposal}
      selected={selected}
      testId={`view-${raw.view}`}
      className="w-full p-3"
    >
      <MonoLabel className="mb-2 flex items-center gap-1.5">
        <Radio aria-hidden="true" size={12} className="text-[var(--accent)]" />
        {messages.view.live} · {heading}
        {raw.view === "storyboard" && raw.shots.length > 0 && (
          <>
            {" "}
            · {formatRange(raw.shots[0]?.start_s ?? null, raw.shots.at(-1)?.end_s ?? null) ?? ""}
          </>
        )}
      </MonoLabel>
      {raw.view === "storyboard" && <Storyboard shots={raw.shots} />}
      {raw.view === "board" && <Board shots={raw.shots} />}
      {raw.view === "compare" && <Compare locations={raw.locations} />}
      {raw.view === "callsheet" && <CallSheet rows={raw.rows} />}
      {raw.view === "brief" && <Brief content={raw} />}
    </NodeShell>
  );
}

export function LiveViewNode({ data, selected }: RjNodeProps) {
  return (
    <>
      <LiveViewView node={data.node} selected={selected} />
      <Handles />
    </>
  );
}
