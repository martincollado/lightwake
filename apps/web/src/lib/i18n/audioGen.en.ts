// SPDX-License-Identifier: AGPL-3.0-or-later
// Typed from audioGen.es.ts so a missing key fails the build.
import type { audioGenEs } from './audioGen.es.ts';

export const audioGenEn: typeof audioGenEs = {
  music: {
    open: 'Generate music',
    title: 'Generate music',
    intro:
      'This makes a new piece in the project. The active one is left alone: you listen and activate it yourself. You will see the cost and must approve it before anything is generated.',
    provider: 'Provider',
    providers: {
      lyria: 'Lyria (Vertex)',
      elevenlabs: 'ElevenLabs',
    },
    prompt: 'How it should sound',
    promptHint: 'Starts from the project vision and style. Edit it: music is judged by ear.',
    duration: 'Length (s)',
    durationHint: 'Between 3 and 600 seconds.',
    lyriaClip:
      'Lyria makes one instrumental clip of about 30 seconds; the length cannot be chosen.',
    lyriaEnglish:
      'Lyria understands (US) English best. Your text looks Spanish: translate it if the result is not what you wanted.',
    instrumental: 'Instrumental only',
    name: 'Piece name',
    namePlaceholder: 'An automatic name is used when this is empty',
    realFirst:
      'The music that sounds best is usually what you pick or record yourself. This is an alternative to try, not the end.',
    estimate: 'Work out the cost',
    estimating: 'Working it out…',
    target: 'Music track',
    done: 'Music generated: it is a new piece, not activated.',
    doneActive: 'Music generated and activated, because the project had none.',
  },
  sfx: {
    open: 'Generate effect',
    title: 'Generate sound effect',
    intro:
      'The effect is kept as a candidate of this cue. It does not replace the cue file until you press “Use this one”.',
    prompt: 'What it should sound like',
    duration: 'Length (s)',
    durationHint: 'Between 0.5 and 30 seconds; by default, as long as the cue.',
    recordFirst:
      'Better to record it for real: clip on the DJI Mic and capture the actual sound on location. The generated one is plan B.',
    fakeWarning:
      'Generated children and crowd sounds tend to sound fake. Record the real thing for those.',
    target: 'Cue',
    done: 'Effect generated: listen to it and press “Use this one” if it works.',
  },
  noKey: 'Add your ElevenLabs key in Settings',
  noKeyLink: 'Open Settings',
  needsVertex: 'Lyria only works when the instance uses Vertex AI.',
  needsViewer: 'Your role cannot generate.',
  errors: {
    prompt: 'Write how it should sound.',
    seconds: 'The length is not valid for this model.',
    provider: 'Pick an available provider.',
    estimateFailed: 'The cost could not be worked out. Nothing was spent.',
    approveFailed: 'Could not approve.',
    runFailed: 'The generation failed. See Spend for what was recorded.',
  },
  approved: {
    title: 'Approved, not generated yet',
    body: 'Approved for {cost}. Nothing has been sent yet: press “Generate now” when you want.',
    networkOff: 'This instance does not allow AI calls to leave: it cannot generate.',
    discard: 'Discard',
    run: 'Generate now · {cost}',
    running: 'Generating…',
    runningHint: 'It can take a minute or two. Do not leave this page.',
    seeSpend: 'See spend',
  },
  versions: {
    title: 'Music versions',
    empty: 'No pieces yet. Generate one or upload a file.',
    active: 'Active',
    activate: 'Activate',
    activating: 'Activating…',
    generated: 'Generated',
    noAudio: 'No audio file',
    listen: 'Listen to {name}',
    stop: 'Stop {name}',
    activated: 'Piece activated.',
  },
  cueVersions: {
    title: 'Generated effects',
    empty: 'No generated effects for this cue yet.',
    inUse: 'In use',
    use: 'Use this one',
    using: 'Applying…',
    version: 'Candidate {n}',
    listen: 'Listen to candidate {n}',
    used: 'The cue now uses that effect.',
  },
};
