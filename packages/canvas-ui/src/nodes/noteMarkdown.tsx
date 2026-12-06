// SPDX-License-Identifier: AGPL-3.0-or-later

import { Image as ImageIcon, Link2 } from "lucide-react";
import MarkdownIt, { type Token } from "markdown-it";
import { Fragment, type ReactNode, useMemo } from "react";

/**
 * A note's text is a small Markdown subset (titles, paragraphs, lists, checkboxes, quotes, bold,
 * italic, `lw://` links and images). It is painted from markdown-it's TOKENS into React elements,
 * never as HTML: the parser runs with `html: false` and nothing is injected, so the text of a note
 * (written by a person, the phone app or an agent) cannot add markup.
 */
const md = new MarkdownIt("commonmark", { html: false, linkify: false, typographer: false });

/** `lw://shot/<uuid>` and friends: what a note may point at inside the platform. */
export const LW_KINDS = ["shot", "site", "ref", "asset"] as const;
export type LwKind = (typeof LW_KINDS)[number];

export function parseLwLink(href: string): { kind: LwKind; id: string } | null {
  const m = /^lw:\/\/(shot|site|ref|asset)\/([0-9a-fA-F-]{8,40})$/.exec(href.trim());
  return m ? { kind: m[1] as LwKind, id: m[2] as string } : null;
}

interface Tree {
  type: string;
  token: Token;
  children: Tree[];
  /** `- [ ]` / `- [x]` list items: undefined for the others. */
  task?: boolean;
  checked?: boolean;
}

/** Flat tokens (open / close / leaf) -> a tree. Inline tokens carry their own children. */
function toTree(tokens: Token[]): Tree[] {
  const root: Tree = { type: "root", token: tokens[0] as Token, children: [] };
  const stack: Tree[] = [root];
  for (const token of tokens) {
    const top = stack[stack.length - 1] as Tree;
    if (token.nesting === 1) {
      const node: Tree = { type: token.type.replace(/_open$/, ""), token, children: [] };
      top.children.push(node);
      stack.push(node);
    } else if (token.nesting === -1) {
      if (stack.length > 1) stack.pop();
    } else if (token.type === "inline") {
      top.children.push({
        type: "inline",
        token,
        children: toTree(token.children ?? []),
      });
    } else {
      top.children.push({ type: token.type, token, children: [] });
    }
  }
  return root.children;
}

const TASK = /^\[( |x|X)\][ \t]+/;

/** Marks `list_item`s whose text starts with `[ ] ` or `[x] ` and takes that prefix off the text. */
function markTasks(nodes: Tree[]): void {
  for (const node of nodes) {
    if (node.type === "list_item") {
      const paragraph = node.children.find((c) => c.type === "paragraph");
      const inline = paragraph?.children.find((c) => c.type === "inline");
      const first = inline?.children[0];
      const found = first?.type === "text" ? TASK.exec(first.token.content) : null;
      if (first && found) {
        node.task = true;
        node.checked = found[1] !== " ";
        first.token.content = first.token.content.slice(found[0].length);
      }
    }
    markTasks(node.children);
    if (node.type === "inline") continue;
  }
}

export interface NoteMarkdownLabels {
  /** The chip that stands for an `![](lw://asset/…)` image (images are not loaded in the card). */
  image: string;
}

function Chip({ icon, children, kind }: { icon: ReactNode; children: ReactNode; kind: string }) {
  return (
    <span
      data-lw={kind}
      className="mx-0.5 inline-flex max-w-full items-center gap-1 rounded-[var(--radius-sm)] border border-[var(--border)] bg-[var(--surface)] px-1.5 py-px align-baseline text-[11px] leading-snug text-[var(--fg)]"
    >
      {icon}
      <span className="truncate">{children}</span>
    </span>
  );
}

function inline(nodes: Tree[], labels: NoteMarkdownLabels): ReactNode[] {
  return nodes.map((n, i) => {
    const key = i;
    const kids = () => inline(n.children, labels);
    switch (n.type) {
      case "text":
        return <Fragment key={key}>{n.token.content}</Fragment>;
      case "softbreak":
      case "hardbreak":
        return <br key={key} />;
      case "strong":
        return <strong key={key}>{kids()}</strong>;
      case "em":
        return <em key={key}>{kids()}</em>;
      case "code_inline":
        return (
          <code key={key} className="font-[family-name:var(--font-mono)] text-[11px]">
            {n.token.content}
          </code>
        );
      case "link": {
        const href = String(n.token.attrGet("href") ?? "");
        if (parseLwLink(href)) {
          const kind = parseLwLink(href)?.kind ?? "ref";
          return (
            <Chip key={key} kind={kind} icon={<Link2 aria-hidden="true" size={10} />}>
              {kids()}
            </Chip>
          );
        }
        if (/^https?:\/\//i.test(href)) {
          return (
            <a
              key={key}
              href={href}
              target="_blank"
              rel="noopener noreferrer nofollow"
              className="nodrag text-[var(--accent)] underline underline-offset-2"
            >
              {kids()}
            </a>
          );
        }
        return <Fragment key={key}>{kids()}</Fragment>; // any other scheme: just the text
      }
      case "image":
        return (
          <Chip key={key} kind="asset" icon={<ImageIcon aria-hidden="true" size={10} />}>
            {labels.image}
          </Chip>
        );
      default:
        return <Fragment key={key}>{n.token.content}</Fragment>;
    }
  });
}

function blocks(nodes: Tree[], labels: NoteMarkdownLabels): ReactNode[] {
  return nodes.map((n, i) => {
    const key = i;
    switch (n.type) {
      case "heading": {
        const level = Number(n.token.tag.slice(1)) || 3;
        return (
          <div
            key={key}
            role="heading"
            aria-level={level}
            className={`mt-1 first:mt-0 font-[family-name:var(--font-display)] font-semibold ${
              level <= 2 ? "text-[13px]" : "text-[12px]"
            }`}
          >
            {blocks(n.children, labels)}
          </div>
        );
      }
      case "paragraph":
        return (
          <p key={key} className="my-0.5 first:mt-0 last:mb-0">
            {blocks(n.children, labels)}
          </p>
        );
      case "inline":
        return <Fragment key={key}>{inline(n.children, labels)}</Fragment>;
      case "bullet_list":
        return (
          <ul key={key} className="my-0.5 list-disc pl-4">
            {blocks(n.children, labels)}
          </ul>
        );
      case "ordered_list":
        return (
          <ol key={key} className="my-0.5 list-decimal pl-4">
            {blocks(n.children, labels)}
          </ol>
        );
      case "list_item":
        return n.task ? (
          <li
            key={key}
            className="-ml-4 flex list-none gap-1.5"
            data-task={n.checked ? "done" : "todo"}
          >
            <span aria-hidden="true" className="shrink-0">
              {n.checked ? "☑" : "☐"}
            </span>
            <div className={n.checked ? "text-[var(--fg-muted)] line-through" : undefined}>
              {blocks(n.children, labels)}
            </div>
          </li>
        ) : (
          <li key={key}>{blocks(n.children, labels)}</li>
        );
      case "blockquote":
        return (
          <blockquote
            key={key}
            className="my-0.5 border-l-2 border-[var(--border)] pl-2 text-[var(--fg-muted)]"
          >
            {blocks(n.children, labels)}
          </blockquote>
        );
      case "fence":
      case "code_block":
        return (
          <pre
            key={key}
            className="my-0.5 overflow-hidden whitespace-pre-wrap font-[family-name:var(--font-mono)] text-[11px]"
          >
            {n.token.content}
          </pre>
        );
      case "hr":
        return <hr key={key} className="my-1 border-[var(--border)]" />;
      default:
        return n.token.content ? <p key={key}>{n.token.content}</p> : null;
    }
  });
}

/** The painted tree of a note's text. Pure: the same text gives the same elements. */
export function renderNoteMarkdown(text: string, labels: NoteMarkdownLabels): ReactNode[] {
  const tree = toTree(md.parse(text, {}));
  markTasks(tree);
  return blocks(tree, labels);
}

export function NoteMarkdown({ text, labels }: { text: string; labels: NoteMarkdownLabels }) {
  const body = useMemo(() => renderNoteMarkdown(text, labels), [text, labels]);
  return <div className="space-y-0.5 break-words">{body}</div>;
}
