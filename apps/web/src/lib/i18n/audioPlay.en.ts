// SPDX-License-Identifier: AGPL-3.0-or-later
// E15 · Listening to the timeline, side lists and detail. English block; the shape comes from
// audioPlay.es.ts so a missing key fails the build.
import type { audioPlayEs } from './audioPlay.es.ts';

export const audioPlayEn: typeof audioPlayEs = {
  transport: {
    label: 'Playback',
    play: 'Play',
    pause: 'Pause',
    stop: 'Stop and go back to the start',
    position: 'Position on the timeline',
    positionHint: 'Click the ruler to jump to that point.',
    follow: 'Follow playhead',
    followHint: 'The timeline scrolls with the playhead',
    modeLabel: 'What to listen to',
    modeLayers: 'Project layers',
    modeMix: 'Reference mix',
    loading: 'Loading audio {done}/{total}…',
    nothing: 'No clip has an audio file yet: there is nothing to play.',
    partial: '{n} audio files could not be read and are skipped.',
    failed: 'The audio could not be loaded.',
    mixMissing: 'The reference mix could not be loaded.',
  },
  track: {
    mute: 'Mute {lane}',
    solo: 'Solo {lane}',
    muteShort: 'M',
    soloShort: 'S',
  },
  listen: {
    play: 'Listen',
    stop: 'Stop',
    take: 'Listen to this take',
    stopTake: 'Stop this take',
    noFile: 'No audio file',
    noFileHint: 'This item has no audio file to listen to yet.',
  },
  inspector: {
    title: 'Detail',
    emptyTitle: 'Nothing selected',
    emptyBody: 'Pick a voice clip, a cue or a music segment to listen to it and edit it here.',
  },
  side: {
    label: 'Lists and mix',
    music: 'Music',
    record: 'Sounds',
    report: 'Mix',
  },
  script: {
    label: 'Voice script',
    position: '{code} of {n}',
    follow: 'Follow text',
    followHint: 'The script scrolls on its own as it plays.',
    jump: 'Go to {code} ({at})',
    unplaced: 'Not placed',
    empty: 'No voice text yet. Write it in Texts and it shows up here.',
  },
  record: {
    summary: '{sounds} sounds in {shots} shots',
    summaryNoShots: '{sounds} sounds',
    show: 'Show the list',
    hide: 'Hide the list',
    filter: 'Filter sounds',
    filterPlaceholder: 'Search a sound or shot',
    byShot: 'By shot',
    byKind: 'By kind',
    view: 'Group',
    noShot: 'No shot',
    noMatch: 'No sound matches the search.',
    kinds: {
      shot: 'Asked for by the shot',
      cue: 'Cues to record',
      extra: 'List extras',
    },
    shotChip: 'Shot {code}',
  },
  reportPlay: {
    play: 'Listen to the reference mix',
    stop: 'Stop the reference mix',
    none: 'There is no audio file of the reference mix yet: the Mac only uploads its report for now.',
  },
};
