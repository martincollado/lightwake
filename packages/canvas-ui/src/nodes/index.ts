// SPDX-License-Identifier: AGPL-3.0-or-later
import type { NodeTypes } from "@xyflow/react";
import type { NodeKind } from "../types";
import { LiveViewNode } from "./LiveViews";
import { ShotNode } from "./ShotCard";
import { SketchNode } from "./SketchNode";
import {
  FileNode,
  HeadingNode,
  ImageNode,
  InfoNode,
  LinkNode,
  LocationNode,
  NoteNode,
  PartGroupNode,
  VoiceBlockNode,
} from "./simple";

export const nodeTypes: NodeTypes & Record<NodeKind, unknown> = {
  shot: ShotNode,
  part: PartGroupNode,
  group: PartGroupNode,
  location: LocationNode,
  voice_block: VoiceBlockNode,
  document: InfoNode,
  permit: InfoNode,
  note: NoteNode,
  image: ImageNode,
  file: FileNode,
  link: LinkNode,
  sketch: SketchNode,
  heading: HeadingNode,
  view: LiveViewNode,
};

export * from "./LiveViews";
export * from "./ShotCard";
export * from "./SketchNode";
export * from "./simple";
