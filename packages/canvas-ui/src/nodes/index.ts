// SPDX-License-Identifier: AGPL-3.0-or-later
import type { NodeTypes } from "@xyflow/react";
import type { ComponentType } from "react";
import type { NodeKind } from "../types";
import { LiveViewNode } from "./LiveViews";
import { ShotNode } from "./ShotCard";
import { SketchNode } from "./SketchNode";
import type { RjNodeProps } from "./shell";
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
import { withTags } from "./tagged";

export const nodeTypes: NodeTypes & Record<NodeKind, unknown> = {
  shot: withTags(ShotNode as ComponentType<RjNodeProps>),
  part: PartGroupNode,
  group: PartGroupNode,
  location: withTags(LocationNode as ComponentType<RjNodeProps>),
  voice_block: withTags(VoiceBlockNode as ComponentType<RjNodeProps>),
  document: withTags(InfoNode as ComponentType<RjNodeProps>),
  permit: withTags(InfoNode as ComponentType<RjNodeProps>),
  note: withTags(NoteNode as ComponentType<RjNodeProps>),
  image: withTags(ImageNode as ComponentType<RjNodeProps>),
  file: withTags(FileNode as ComponentType<RjNodeProps>),
  link: withTags(LinkNode as ComponentType<RjNodeProps>),
  sketch: withTags(SketchNode as ComponentType<RjNodeProps>),
  heading: withTags(HeadingNode as ComponentType<RjNodeProps>),
  view: withTags(LiveViewNode as ComponentType<RjNodeProps>),
};

export * from "./LiveViews";
export * from "./ShotCard";
export * from "./SketchNode";
export * from "./simple";
