// SPDX-License-Identifier: AGPL-3.0-or-later
// "Connect your Mac": how to install and connect the Mac program (lightwake-local) and where to find
// the card folder. English block; the shape comes from runner.es.ts so a missing key fails the build.
import type { runnerEs } from './runner.es.ts';

export const runnerEn: typeof runnerEs = {
  title: 'Connect your Mac',
  firstTime: 'First time? How to connect your Mac',
  intro:
    'This step happens on the Mac that has the cards and DaVinci Resolve, not in the browser. It takes a few minutes and you only do it once.',
  openTerminal:
    'Open Terminal: press ⌘ + Space, type "Terminal" and press Return. Paste each command there and press Return.',
  stepInstallTitle: 'Install uv (once)',
  stepInstallBody:
    'uv is the tool that downloads and starts the Lightwake program. You do not need Python: uv brings its own.',
  stepInstallAlt: 'or, if you use Homebrew:',
  stepInstallDocs: 'More options in the uv documentation',
  stepFfmpegBody: 'To take stills from the takes you also need ffmpeg (once):',
  stepConnectTitle: 'Connect the Mac to your Lightwake',
  stepConnectToken: 'Create a token in',
  stepConnectTokenLink: 'Account › MCP connections',
  stepConnectTokenAfter: 'and copy it. Then run:',
  stepConnectHidden:
    'It asks for the token and shows nothing while you paste it. It is saved only on this Mac, in your settings folder, and you can revoke it from the same place at any time.',
  stepFolderTitle: 'Find the card folder',
  stepFolderBody:
    'Plug in the card (or the camera over USB). It shows up in Finder under "Locations" with the card name, and its folder is /Volumes/CARD_NAME.',
  stepFolderWhere:
    'The videos are usually in DCIM/… (Nikon and most cameras, DJI drones, Osmo and Action) or in PRIVATE/M4ROOT/CLIP (Sony). Pick the folder that has the clips in it.',
  stepFolderDrag:
    'Tip: copy the command, paste it into Terminal as it is (it ends in "--folder ") and drag the folder from Finder onto the Terminal window: its path is typed for you.',
  folderLabel: 'Card folder (optional)',
  folderPlaceholder: '/Volumes/CARD_NAME/DCIM/100NIKON',
  folderHint:
    'If you type it here, the command below comes out complete, with any quotes it needs.',
  runTitle: 'Run the command',
  runWhere: 'It runs on the Mac, not here.',
  rushesWhat:
    'Takes one still of each take and uploads only those stills: the video never leaves the Mac.',
  conformWhat:
    'Builds the timeline in DaVinci Resolve with the takes in montage order. DaVinci Resolve has to be open.',
  resolveWhat:
    'Builds the animatic in DaVinci Resolve with the shots, voice and music of this package. DaVinci Resolve has to be open.',
  executeTitle: 'What "--execute" does',
  executeBody:
    'With "--execute" the command does the real work. Without it, it only rehearses: it counts what it would do and writes and uploads nothing. Remove it to try first.',
  copy: 'Copy',
  copyCommand: 'Copy command',
  copied: 'Copied',
  copyByHand: 'Copy it by hand',
  copyFailed: 'Could not copy; select the command and copy it by hand.',
  folderToken: '‹folder›',
  upToDate: 'Each run checks that it uses the latest version of the program.',
};
