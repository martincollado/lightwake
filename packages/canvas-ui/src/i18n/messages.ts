// SPDX-License-Identifier: AGPL-3.0-or-later

/** Every visible string of the component. Placeholders use `{name}` (see `format`). */
export interface Messages {
  reality: { safe: string; permit: string; to_check: string; changed: string };
  node: {
    proposal: string;
    essential: string;
    convertToShot: string;
    imageChip: string;
    pinned: string;
    photoNote: string;
    noFrame: string;
    noImage: string;
    openLink: string;
    notePlaceholder: string;
    newNote: string;
    part: string;
    voice: string;
    location: string;
    document: string;
    permit: string;
    sketch: string;
    unknownKind: string;
    empty: string;
  };
  photo: {
    landscape: string;
    portrait: string;
    square: string;
    takes: string; // "{n} takes"
    web: string;
    print: string;
    instagram_feed: string;
    instagram_story: string;
    other: string;
  };
  view: {
    live: string;
    storyboard: string;
    board: string;
    compare: string;
    callsheet: string;
    pending: string;
    shot: string;
    discarded: string;
    noShots: string;
    sun: string;
    time: string;
    code: string;
    place: string;
    permitCol: string;
    brief: string;
    briefObjective: string;
    briefKeyPoints: string;
    briefDeliverables: string;
    briefOpen: string;
    briefEdited: string; // "edited {when}"
    briefEmpty: string;
    briefOwn: string;
  };
  comments: {
    pin: string;
    pinUnread: string;
    pinResolved: string;
    pill: string; // "{n} threads"
    pillResolved: string;
    pillNew: string; // "{n} new"
    draft: string;
  };
  toolbar: {
    label: string;
    select: string;
    hand: string;
    note: string;
    newShot: string;
    connect: string;
    zoom: string;
    fit: string;
    jumpToPart: string;
    jumpPlaceholder: string;
    layout: string;
    layoutParts: string;
    layoutSites: string;
    layoutTime: string;
    layoutGrid: string;
    layoutSelection: string;
    layoutKinds: string;
    layoutTags: string;
    layoutByScript: string;
    layoutByGroup: string;
    layoutFree: string;
    layoutNew: string;
    layoutWithin: string;
    withinCode: string;
    withinTime: string;
    withinAsIs: string;
    layoutUndoHint: string; // "Every arrange is undone in one go with {keys}"
    arrangedTags: string; // "Arranged by tags: {groups} groups, {n} nodes. {keys} puts it back."
    arrangedKinds: string;
    undo: string;
    redo: string;
    undoWhat: string; // "Undo: {what}"
    redoWhat: string; // "Redo: {what}"
    undoFailed: string;
    redoFailed: string;
    comment: string;
    layoutFailed: string;
    minimap: string;
    semanticZoom: string;
    sketch: string;
  };
  /** What an undo step was, in the toolbar's tooltip ({n}: how many). */
  history: Record<
    "move" | "arrange" | "add" | "remove" | "connect" | "disconnect" | "tag",
    { one: string; many: string }
  >;
  sketch: {
    node: string;
    untitled: string;
    titleLabel: string;
    titlePlaceholder: string;
    draw: string;
    done: string;
    tools: string;
    pen: string;
    eraser: string;
    pencil: string;
    marker: string;
    highlighter: string;
    eraserStroke: string; // eraser that removes whole strokes
    eraserArea: string; // eraser that removes only what it passes over
    lasso: string;
    lassoDelete: string; // deletes what the lasso holds
    shapes: string;
    shapeNames: { line: string; arrow: string; rect: string; ellipse: string };
    shapesNote: string;
    width: string; // "Width" of the stroke
    widths: { thin: string; medium: string; thick: string };
    undo: string;
    text: string;
    textBox: string; // the text field being typed in
    textPlaceholder: string;
    textSmaller: string;
    textBigger: string;
    textSize: string; // "Text size"
    paper: string;
    papers: { paper: string; ivory: string; blue: string; grey: string };
    style: string; // "Style": the set of colours of the sketch
    styles: { classic: string; notebook: string; slate: string };
    /** The short name under each style card (Pen E99f): the full one stays its accessible name. */
    styleShort: { classic: string; notebook: string; slate: string };
    /** Paper names of the styles whose papers are not the classic ones. */
    stylePapers: {
      notebook: { paper: string; ivory: string; blue: string; grey: string };
      slate: { paper: string; ivory: string; blue: string; grey: string };
    };
    styleNote: string;
    chalk: string; // the light ink of the slate style (its `fg`)
    warn: string; // amber, offered again in the slate style
    inkHeading: string; // "Ink · {name}"
    exportLabel: string;
    exportTitle: string;
    exportPng: string;
    exportPngHint: string;
    exportSvg: string;
    exportSvgHint: string;
    exportFailed: string;
    colors: string;
    fg: string;
    destructive: string;
    info: string;
    ok: string;
    violet: string;
    surface: string;
    empty: string;
    full: string;
    saving: string;
    saved: string;
    saveFailed: string;
  };
  presence: {
    following: string; // "{name}"
    stopFollowing: string;
    escKey: string;
    sees: string; // "{part}", "{zoom}"
    seesBoard: string; // "{zoom}"
    gone: string; // "{name}"
    moves: string; // "{name}", "{what}"
    movesNode: string;
    avatarOf: string; // "{name}"
    cursorOf: string; // "{name}"
  };
  agent: {
    byline: string; // "{name}", "{behalf}"
    idle: string;
    idleLabel: string; // "{ago}"
    stripTitle: string; // "{name}"
    stripToggle: string;
    followingAgent: string; // "{name}", "{behalf}"
    cursorOf: string; // "{name}", "{behalf}"
    now: string;
    secondsAgo: string; // "{n}"
    minutesAgo: string; // "{n}"
    writtenBy: string; // "{name}", "{behalf}"
    writtenByNoBehalf: string; // "{name}"
  };
  ask: {
    label: string;
    contextBoard: string;
    contextSelection: string;
    contextSelectionOne: string;
    placeholder: string;
    send: string;
    thinking: string;
    shortcut: string;
    error: string;
    /** The guardrail refused the request: a key or a token (the coarse reason the API gives). */
    blockedSecrets: string;
    blockedOther: string;
    /** The guardrail could not check it: nothing was sent. */
    notChecked: string;
    edit: string;
    retry: string;
  };
  proposal: {
    title: string;
    titleOne: string;
    changes: string;
    criteria: string;
    paidLabel: string;
    paidNote: string;
    accept: string;
    acceptOne: string;
    acceptNone: string;
    discard: string;
    close: string;
    undoNote: string;
    estimatedCost: string;
    applied: string;
    discarded: string;
  };
  sentence: {
    label: string;
    title: string;
    hint: string;
    placeholder: string;
    submit: string;
    working: string;
    tooShort: string;
    error: string;
    steps: string;
  };
  board: {
    label: string;
    title: string;
    titleOne: string;
    vision: string;
    parts: string;
    shots: string;
    places: string;
    voice: string;
    visionValue: string;
    partsValue: string;
    placesValue: string;
    voiceValue: string;
    none: string;
    notDone: string;
    notDoneFrames: string;
    notDoneReality: string;
    notDoneVoice: string;
    acceptBoard: string;
    review: string;
    hideReview: string;
    another: string;
  };
  batch: {
    label: string;
    selected: string;
    map: string;
    orderBySun: string;
    group: string;
    checkReality: string;
    checkRealityRequest: string;
    generateFrames: string;
    guideWithThese: string;
    remove: string;
    removeNote: string;
  };
  /** «Etiquetar»: free tags on a selection, and the frames of «Arrange by kind / by tags». */
  tags: {
    action: string;
    label: string;
    input: string;
    placeholder: string;
    create: string; // "Create «{tag}»"
    onBoard: string;
    none: string;
    hint: { one: string; many: string }; // "↵ add to the {n} · Esc close"
    failed: string;
    chips: string;
  };
  group: {
    untagged: string;
    kinds: Record<
      | "shot"
      | "part"
      | "location"
      | "voice_block"
      | "document"
      | "permit"
      | "note"
      | "image"
      | "file"
      | "link"
      | "sketch"
      | "group"
      | "heading"
      | "view",
      string
    >;
  };
  selection: {
    label: string;
    selected: { one: string; many: string }; // "{n} nodes"
    arrange: string;
    remove: string;
  };
  edge: {
    free: string;
    sequence: string;
    inspires: string;
    alternative: string;
    reference: string;
    remove: string;
  };
  drop: { hint: string };
  status: { loading: string; error: string; retry: string };
}
