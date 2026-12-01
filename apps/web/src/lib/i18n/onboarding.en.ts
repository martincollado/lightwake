// SPDX-License-Identifier: AGPL-3.0-or-later
// Templates, first run, first steps and empty states (DESIGN.md §6j, E93 and M93). English block;
// the shape comes from onboarding.es.ts so a missing key fails the build.
import type { onboardingEs } from './onboarding.es.ts';

export const onboardingEn: typeof onboardingEs = {
  welcome: {
    greeting: 'Hello, {name}',
    greetingAnon: 'Hello',
    title: 'Plan your first shoot',
    lead: 'Lightwake sorts out what happens before the camera rolls: the idea, the shots with their place and light, the sound and the guide for your phone. Pick how to start; nothing is final.',
    paths: {
      template: {
        eyebrow: 'Recommended',
        title: 'With a template',
        body: 'Short film, documentary, brand piece, trip, music video or photo. It brings parts, example shots and lists.',
        action: 'See templates',
      },
      example: {
        eyebrow: 'No risk',
        title: 'Explore an example',
        body: '«Marea baja», an invented 2-minute short with 2 parts, 5 shots, sites and a guide. Touch everything: it can be restored.',
        action: 'Open the example',
        opening: 'Opening…',
      },
      assistant: {
        eyebrow: 'With AI',
        title: 'Tell the assistant',
        body: 'Write the idea in one sentence and the assistant proposes the brief, the parts and the shots. You accept what you want.',
        action: 'Write the idea',
      },
    },
    wayTitle: 'The path of a project',
    way: {
      idea: { title: 'Idea', body: 'Brief and the three questions' },
      shots: { title: 'Shots', body: 'Place, sun, tide and permit' },
      sound: { title: 'Sound', body: 'Voice, music and silences' },
      shoot: { title: 'Shoot', body: 'Guide and day plan on your phone' },
      edit: { title: 'Edit', body: 'Animatic and conform in Resolve' },
    },
    mcpHint:
      'Already working with Claude? Connect the MCP in Account → MCP connections and ask it «create the project for my short»: it will show up here.',
    failed: 'The project could not be created. Try again.',
  },
  gallery: {
    title: 'New project',
    lead: 'Start from a template: it brings parts, example shots, criteria and the «before leaving» list. Everything can be changed later.',
    filtersLabel: 'Template type',
    filterAll: 'All',
    filterVideo: 'Video',
    filterPhoto: 'Photo',
    chosen: 'Chosen',
    metaVideo: 'Video',
    metaPhoto: 'Photo',
    partsCount: { one: '{n} part', other: '{n} parts' },
    shotsCount: { one: '{n} shot', other: '{n} shots' },
    takesCount: { one: '{n} take', other: '{n} takes' },
    structureLabel: 'Structure of the template',
    otherWayTitle: 'Or start another way',
    blank: { title: 'Blank', body: 'An empty project, with no parts or shots.' },
    sentence: { title: 'From a sentence', body: 'Tell the assistant and it proposes the board.' },
    import: { title: 'Import', body: 'A planos.json or the project Claude made.' },
    loadFailed: 'The templates could not be loaded.',
    empty: 'No template of this type.',
    previewTitle: '{name} · preview',
    previewDuration: 'Approximate length: {duration}',
    partLabel: 'Part {n}',
    untitled: 'New project',
    sentenceLabel: 'Your idea in one sentence',
    sentencePlaceholder: 'A 3-minute short about…',
    sentenceHint:
      'Nothing is created until you send it. The assistant proposes the brief, the parts and the shots.',
    propose: 'Propose a board',
    bringsTitle: 'What it brings',
    brings: {
      brief: 'Brief with the director’s three questions',
      examples: '{shots} of example with type, lens and light',
      criteria: 'Director criteria for the assistant',
      checklists: '«Before leaving» list and sounds to record',
      canvas: 'Canvas laid out by parts',
      voice: 'Example voice texts',
    },
    nameLabel: 'Project name',
    namePlaceholder: 'Winter lighthouse',
    nameHint:
      'Example shots carry «Example» until you change them; delete them all at once from Shots.',
    blankHint: 'It is created empty. Fill it by hand, with the assistant or by importing.',
    cancel: 'Cancel',
    create: 'Create project',
    creating: 'Creating…',
    failed: 'The project could not be created. Try again.',
    templates: {
      cortometraje: {
        name: 'Short film',
        description: 'Fiction with an arc: setup, trigger, complication, climax and close.',
      },
      'documental-corto': {
        name: 'Short documentary',
        description: 'A brief portrait of a person, a trade or a place, with a guiding voice.',
      },
      'pieza-de-marca': {
        name: 'Brand piece',
        description: 'A short ad: hook, product in use and a closing call.',
      },
      'viaje-o-familia': {
        name: 'Trip or family',
        description: 'A video memory: departure, road, destination and return.',
      },
      videoclip: {
        name: 'Music video',
        description: 'Image in service of a song: verses, chorus and bridge.',
      },
      'sesion-de-foto': {
        name: 'Photo session',
        description: 'Portrait or product: portraits, details and mood, with takes per photo.',
      },
    },
  },
  firstSteps: {
    title: 'First steps',
    summary: '{done} of {total} · about 20 minutes to get the shoot guide on your phone',
    summaryShort: '{done} of {total}',
    progressLabel: 'First steps progress',
    stepsLabel: 'Steps',
    hide: 'Hide',
    hideLong: 'Hide the first steps',
    stepWord: 'Step {n}',
    state: { done: 'Done', current: 'Now', pending: 'Pending' },
    steps: {
      template: {
        title: 'Pick a template',
        explain: 'You already have the structure of the project: parts, shots and lists.',
      },
      brief: {
        title: 'Write the brief',
        explain:
          'Say what it is about and what changes: the angle and the contrasts. With that the assistant and the guided chain know what to suggest.',
        action: 'Write the brief',
        assistant: 'Adapt with the assistant',
      },
      shots: {
        title: 'Change the example shots',
        titleNone: 'Add your shots',
        explain:
          'The template put {n} shots marked «Example». Change them for your own one by one, ask the assistant to adapt them to your brief, or delete them all and start from your parts.',
        explainNone:
          'There are no shots yet. Add the first one or let the assistant propose a first list.',
        action: 'Go to the shots',
        assistant: 'Adapt with the assistant',
      },
      sites: {
        title: 'Set the sites',
        explain:
          'Say where you will shoot. Lightwake works out the light, sun and tide of each shot; without a site it cannot.',
        action: 'Go to the sites',
      },
      team: {
        title: 'Invite the team',
        explain:
          'If you will not shoot alone, invite whoever helps. It is optional: do it whenever you like.',
        action: 'Invite',
      },
      guide: {
        title: 'Export the guide',
        explain:
          'The shoot guide reads on your phone, with no signal. Export it once the shots and sites are ready.',
        action: 'Export the guide',
      },
    },
    detail: {
      done: 'Done',
      todo: 'To do',
      examples: '{n} to review',
      noShots: 'No shots',
      sites: { one: '{n} site', other: '{n} sites' },
      template: 'Chosen',
      siteHint: 'Map, sun and tide',
      teamHint: 'Optional',
      guideHint: 'To the phone',
      briefHint: 'The three questions',
    },
  },
  empty: {
    shots: {
      title: 'No shots yet',
      body: 'A shot is what you will film: where, in what light and what it should feel like. Start from the parts of the brief or let the assistant propose a first list.',
      primary: 'Propose shots',
      secondary: 'Add a shot',
    },
    sites: {
      title: 'No site on the map',
      body: 'Say where you will shoot and Lightwake works out the light, sun and tide of each shot. Upload a photo of the place and pin it with its GPS.',
      primary: 'Add a site',
      secondary: 'Upload scouting photos',
    },
    sound: {
      title: 'Sound comes before the image',
      body: 'Place the voice-over and pick the music on the timeline before shooting: that way you know how long each part runs and which shots are missing.',
      primary: 'Write the voice',
      secondary: 'Pick music',
    },
  },
  examples: {
    pill: 'Example',
    banner:
      '{n} of {total} shots are still examples. Change or delete them whenever you like; they do not appear in the guide or the dossier.',
    deleteAll: 'Delete all {n}',
    confirmTitle: 'Delete the {n} example shots',
    confirmBody:
      'Only the shots still marked as examples are deleted, with their frames, gear and links. Shots you have already changed stay. The following ones are renumbered.',
    deleting: 'Deleting…',
    failed: 'The example shots could not be deleted.',
  },
};
