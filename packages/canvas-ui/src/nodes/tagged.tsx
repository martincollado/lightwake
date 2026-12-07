// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ComponentType } from "react";
import { useCanvasUi } from "../context";
import { TagChips } from "../TagBar";
import type { RjNodeProps } from "./shell";

/** A card with its tags as chips on its bottom edge (frames carry none). */
export function withTags(Card: ComponentType<RjNodeProps>): ComponentType<RjNodeProps> {
  function Tagged(props: RjNodeProps) {
    const { messages, compact } = useCanvasUi();
    const tags = props.data.node.tags ?? [];
    return (
      <>
        <Card {...props} />
        {!compact && tags.length > 0 && <TagChips tags={tags} label={messages.tags.chips} />}
      </>
    );
  }
  Tagged.displayName = `Tagged(${Card.displayName ?? Card.name})`;
  return Tagged;
}
