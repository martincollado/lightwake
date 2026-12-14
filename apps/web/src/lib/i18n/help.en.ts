// SPDX-License-Identifier: AGPL-3.0-or-later
// Public help (/ayuda, E101 and M101 of the design). English block; the shape comes from
// help.es.ts, so a missing key fails the build. Ids are the same in both languages.
import type { helpEs } from './help.es.ts';

export const helpEn: typeof helpEs = {
  meta: {
    title: 'Help',
    description:
      'Short answers for working with Lightwake: the canvas, the guided chain, capture from your phone and the assistant.',
  },
  nav: {
    label: 'Public navigation',
    help: 'Help',
    privacy: 'Privacy',
    signIn: 'Sign in',
    openApp: 'Open Lightwake',
    menu: 'Menu',
  },
  hero: {
    eyebrow: 'Help',
    title: 'How can we help?',
    lead: 'Short answers for working with Lightwake: from the canvas to the shooting guide on your phone.',
  },
  search: {
    label: 'Search the help',
    placeholder: 'Search the help: sketch, capture, spending limit…',
    shortcutHint: 'Press / to search',
    clear: 'Clear the search',
    results: { one: '{n} result for “{query}”', other: '{n} results for “{query}”' },
    emptyTitle: 'Nothing for “{query}”',
    emptyBody: 'Try another word, or go in through one of the sections.',
  },
  home: {
    sections: 'Help sections',
    articles: { one: '{n} article', other: '{n} articles' },
    contactHint: 'Write to us',
  },
  section: {
    nav: 'Sections',
    breadcrumb: 'Breadcrumb',
  },
  fallback: {
    withDesk: 'Write to us from here: we answer in the bell and by email.',
    myTickets: 'My requests',
    write: 'Write to support',
    title: 'Can’t find what you are looking for?',
    withEmail: 'Tell us what you were trying to do and write to us.',
    withoutEmail: 'This instance does not publish a contact address: tell whoever runs it.',
    seeContact: 'See contact',
  },
  contact: {
    withEmail: [
      'Write to {email} if something does not work or something is missing.',
      'Tell us what you were trying to do, what happened and, if you can, on which screen.',
    ],
    withoutEmail: [
      'This instance does not publish a contact address.',
      'Write to whoever runs it, with what you were doing and what happened. If you run it yourself, see the self-hosting guide that ships with the code (docs/self-hosting.md).',
    ],
  },
  sections: {
    empezar: {
      title: 'Getting started',
      summary: 'Create your first project from a template, an example or a sentence.',
      articles: {
        'crear-proyecto': {
          title: 'Create a project',
          body: [
            'The first time you sign in you choose how to start: with a template, by exploring the example, or by telling the assistant a sentence. You can also start blank or import a project. Nothing is final: everything can be changed later.',
            'Templates (short film, documentary, brand piece, travel, music video or photo) come with parts, sample shots, director criteria and the “before leaving” list.',
          ],
        },
        ejemplo: {
          title: 'Explore the example',
          body: [
            '“Marea baja” is an invented 2-minute short with 2 parts, 5 shots, sites and a shooting guide. Touch everything: it can be restored.',
          ],
        },
        'desde-una-frase': {
          title: 'Start from a sentence',
          body: [
            'Write the idea in one sentence and the assistant proposes the brief, the parts and the shots. Nothing is created until you send it, and you accept only what you want.',
            'It needs the workspace to have AI keys: ask whoever manages it if you do not see the option.',
          ],
        },
        'camino-de-un-proyecto': {
          title: 'The path of a project',
          body: [
            'Idea (the brief and the director’s three questions), shots (site, sun, tide and permit), sound (voice, music and silences), shoot (the guide and the day plan on your phone) and edit (the animatic and the conform in DaVinci Resolve).',
            'Lightwake prepares and checks, it does not invent: an unchecked fact is marked “to check” and it never says “you can shoot”.',
          ],
        },
        'trabajar-con-claude': {
          title: 'Working with Claude through MCP',
          body: [
            'Lightwake connects to Claude and other agents through MCP. Account › MCP connections shows your instance’s address and the command to connect Claude Code, and lets you create your own tokens.',
            'A token acts with your role: if you are a viewer, it only reads. What Claude creates shows up in your projects.',
          ],
        },
      },
    },
    lienzo: {
      title: 'Canvas and guided chain',
      summary:
        'Arrange shots into parts, follow the chain from brief to edit and draw sketches on the canvas.',
      articles: {
        'un-proyecto-dos-vistas': {
          title: 'Canvas and chain: one project',
          body: [
            'The canvas and the guided chain are the same project seen two ways. The canvas places cards that point to the project’s data; it does not hold it.',
            'That is why removing a node from the canvas does not delete the shot or anything it stands for.',
          ],
        },
        'etapas-de-la-cadena': {
          title: 'What each stage of the guided chain means',
          body: [
            'The chain walks the project through eleven stages: vision, style, texts, parts, shots, reality, frames, sound, animatic, guide and shoot.',
            'The stages do not force anything: you can jump from one to another. Each says what goes in, what comes out, when it counts as ready and what is missing; “Copy for Claude” takes that stage into your conversation with Claude.',
          ],
        },
        'nodos-del-lienzo': {
          title: 'What is on the canvas',
          body: [
            'Shots, parts (groups with a dashed border), voice blocks, sites, documents and permits, notes, images, files, links, headings and sketches, plus views such as the storyboard or the shoot board.',
            'A note can be turned into a shot. If you drag files onto the canvas they are uploaded as nodes.',
          ],
        },
        'herramientas-del-lienzo': {
          title: 'Canvas tools',
          body: [
            'The toolbar has select, hand, note, new shot and connect, plus zoom, fit view, the minimap, jump to a part and arrange (by parts, by sites or by time).',
            'With two or more shots selected a batch bar appears: map, order by sun, group, check reality, generate frames or prepare the guide with them. Below 45 % zoom, shots are drawn as compact blocks.',
          ],
        },
        'dibujar-un-boceto': {
          title: 'Draw a hand sketch on the canvas',
          body: [
            'In the toolbar, “New sketch” creates a node and opens drawing mode: pen, eraser, undo and four inks (black, red, blue and amber). “Done” or Esc leaves the mode; it saves by itself.',
            'It is built for tablets: the Apple Pencil gives pressure to the pen and the pencil (a finger draws an even width), and with a pencil in sight a finger moves the canvas instead of drawing. On screens under 768 px sketches are view-only. Besides the pen there are a pencil, a marker, a highlighter that goes under the ink, an eraser by stroke or by area, a lasso to move, recolour or delete, and shapes (line, arrow, rectangle, ellipse), the only strokes that close. A sketch holds up to 400 strokes.',
          ],
        },
        'pedir-al-lienzo': {
          title: 'Ask the canvas for something',
          body: [
            'With ⌘K (Ctrl+K on Windows and Linux) you ask something of the whole board or of the selection. The answer arrives as a proposal: ghost nodes with a dashed border and a list of changes you tick or untick before accepting.',
            'Paid changes come unticked, with their cost, and cannot be accepted from there. It needs AI keys in the workspace.',
          ],
        },
        'comentar-y-colaborar': {
          title: 'Comment and work as a team',
          body: [
            'The C key turns comment mode on and off. You see other people’s cursors live and you can follow someone to see what they see; Esc stops following.',
            'What each person can do depends on their role in the workspace and in the project.',
          ],
        },
        'atajos-de-teclado': {
          title: 'Keyboard shortcuts',
          body: [
            '⌘K or Ctrl+K: ask the canvas. C: comment. A: open or close the assistant panel. Esc: stop following someone or leave sketch mode. /: search this help.',
            'Letter shortcuts do nothing while you are typing in a field.',
          ],
        },
      },
    },
    captura: {
      title: 'Capture from your phone',
      summary: 'Save photos, links and notes from another app into your workspace.',
      articles: {
        'que-es-la-captura': {
          title: 'What capture is',
          body: [
            'It means sending what you find to your workspace’s References, and if you want to a project or a shot. If you pick no destination it goes to the inbox. The mobile app does it, through the iOS and Android share sheet, and so does the browser extension.',
            'The licence and the author are never filled in for you: the reference is flagged so you set them yourself.',
          ],
        },
        'conectar-la-app': {
          title: 'Connect the mobile app',
          body: [
            'The app signs in against your instance: a Lightwake page opens where you accept a single permission, saving references. There is no token to copy by hand.',
            'Only owners and editors can capture; a viewer or a client cannot.',
          ],
        },
        'extension-del-navegador': {
          title: 'The browser extension',
          body: [
            'The toolbar button (or Ctrl+Shift+S, Cmd+Shift+S on Mac) opens a window with three tabs: Page (link and title), Image (a screenshot of the visible tab or the image you right-clicked) and Selection (the selected text, saved as a quote). You can also right-click an image or some text and choose “Save to Lightwake”.',
            'Install it from the Chrome Web Store as “Lightwake Clipper” (chromewebstore.google.com/detail/nimiejpdhffjkpobdhhlehlpdmpmamdc). On your own instance you can also build it and load it unpacked (docs/clipper.md, in the code). Connecting opens a Lightwake tab and, if you are already signed in, you only accept.',
          ],
        },
        'destino-y-formatos': {
          title: 'Destination, duplicates and formats',
          body: [
            'You pick the inbox, a project or a shot, and you can add a note. If what you save was already there (the same image, link or text) it is not duplicated: the existing reference comes back.',
            'Images can be JPEG, PNG, WebP or HEIC, up to 25 MiB. A page without an image is saved as a link. The server never downloads a page’s image on its own.',
          ],
        },
        'desconectar-y-caducidad': {
          title: 'Disconnect and permission expiry',
          body: [
            'The capture permission can only save references. In the extension, “Disconnect” also revokes it on the server.',
            'If you do not use a client for 30 days, it asks you to connect again. If you are removed from the workspace or your role changes, the client stops working within seconds.',
          ],
        },
      },
    },
    asistente: {
      title: 'Assistant',
      summary: 'What it can propose, what it sees and how to rate its answers.',
      articles: {
        'que-es-el-asistente': {
          title: 'What the assistant is',
          body: [
            'It is one specialist per stage, present on every screen: Writer, Director, Location scout, Art director, Sound editor and First AD. The screen you are on picks it.',
            'The badge in the top bar shows the specialist and its status, and the A key opens and closes its panel.',
          ],
        },
        'que-ve-el-asistente': {
          title: 'What it sees and where the figures come from',
          body: [
            'It reads the data of the screen and the project. The figures in its warnings are not computed by the model: they come from fixed checks (director criteria, pending items, sun, voice overlaps, duration against the target and the month’s spend) and carry their source.',
            'Warnings show even without an AI key; only the conversation needs a model.',
          ],
        },
        'aceptar-propuestas': {
          title: 'Accept or discard proposals',
          body: [
            'The assistant proposes, you decide. Proposals arrive as cards (and as ghost nodes on the canvas) and you can accept them whole, accept only part or discard them.',
            'Nothing that costs money is applied without your yes: the button shows the estimated cost before you approve.',
          ],
        },
        'lo-que-no-hace': {
          title: 'What the assistant does not do',
          body: [
            'It gives no verdicts: it never says “you can shoot”, “all set” or “it is allowed”. An answer with that kind of phrase is withheld and marked “answer withheld”.',
            'A reality fact (opening hours, permit, tide, coordinates) does not move off “to check” without a note with its source.',
          ],
        },
        'estados-del-asistente': {
          title: 'Statuses: no key, cap, offline',
          body: [
            'The badge can read Active, No key, Cap, Offline, Off or Unpriced. “No key” means the workspace has no AI key; “Cap” means the spending limit was reached.',
            'AI keys are set by the workspace owner in Settings › Integrations, and the spending cap is adjusted in Settings › Spend.',
          ],
        },
        'valorar-respuestas': {
          title: 'Rate an answer',
          body: [
            'Under each answer there is a thumbs up and a thumbs down. With the thumbs down you can add a note (up to 300 characters) saying what was missing. Pressing the marked thumb again takes the rating back.',
          ],
        },
      },
    },
    cuenta: {
      title: 'Account and plan',
      summary:
        'Profile, preferences, team and, on Lightwake Cloud, plan and credits; how to delete your account.',
      articles: {
        'perfil-y-preferencias': {
          title: 'Profile and preferences',
          body: [
            'In Account you see your name and email, which come from the provider you sign in with and are not edited here. Language and theme (light, dark or the system’s) are yours and apply on any device.',
            'The language of a project’s texts (script, shooting guide) is chosen in each project.',
          ],
        },
        'equipo-y-roles': {
          title: 'Team and roles',
          body: [
            'There are four roles: owner, editor, viewer and client. Owners and editors count as editor seats; viewers and clients can be as many as needed.',
            'Invitations and per-project access are managed in Settings › Team and plan (People, Invitations). How many editors a workspace allows depends on the edition and the licence.',
          ],
        },
        'conexiones-mcp': {
          title: 'MCP connections and tokens',
          body: [
            'In Account › MCP connections you create and revoke your tokens. Each token acts with your role, and the same screen shows the address and the command to connect Claude Code.',
          ],
        },
        'plan-y-facturacion': {
          title: 'Plan and billing (Cloud only)',
          body: [
            'This screen (Settings › Plan and billing) only exists on Lightwake Cloud, and only the workspace owner sees it. It shows the current plan, usage (editors, active projects and storage) and lets you change plan; “Manage payment and invoices” opens Stripe’s payment portal in another tab.',
            'If Lightwake runs on your own server, there are no plans or billing.',
          ],
        },
        'creditos-y-gasto': {
          title: 'AI credits and spending cap',
          body: [
            'On Cloud, the credit balance and the monthly cap appear in Settings › Plan and billing, where you can also buy credits. On your own instance, AI runs on the workspace’s keys.',
            'In both cases, Settings › Spend sets who can approve AI spending and how much, and every paid action shows its cost before you confirm it.',
          ],
        },
        'claves-tope-de-gasto': {
          title: 'Your own keys: spend cap and restricted keys',
          body: [
            'With your own key, the provider bills you for every use. Before pasting it, set a spend cap and alerts in the provider account, create a key only for Lightwake (in a separate project and restricted to the API it needs) and revoke it if you think it has leaked. Checked on 5 Dec 2026; provider screens change, so if something does not match, their documentation wins.',
            'Google (Gemini API): in AI Studio, Spend › Monthly spend cap sets a monthly cap per project; it is experimental and a small overage can happen. For an automatic cut-off, a Cloud Billing budget with a spend cap pauses the service at the cap; an alerts-only budget warns but does not cut. Restrict the key to the Gemini API. Docs: aistudio.google.com/docs/billing and docs.cloud.google.com/billing/docs/how-to/budgets-spend-caps.',
            'OpenAI: in the project, Limits › a monthly limit with «Enforce a hard limit»; you can also limit one key. Spend alerts warn but do not cut. Create the key in a project only for Lightwake with «Restricted» permissions. Docs: developers.openai.com/api/docs/guides/spend-limits.',
            'Anthropic: in the Console, Spending › Spend limits sets your own cap. A workspace just for Lightwake can carry its own cap and scopes the key to it. Docs: platform.claude.com/docs/en/manage-claude/workspaces.',
            'With every provider the cap takes a few minutes to apply.',
          ],
        },
        'borrar-la-cuenta': {
          title: 'Delete your account',
          body: [
            'Do it in Account › Profile, with “Delete my account…”. You first see what will be deleted and confirm by typing your email. It is deleted right away and cannot be undone.',
            'Workspaces with nobody else in them are deleted entirely, with their projects and files. In shared ones, projects and comments stay for the others, without your name.',
            'If something stands in the way, the dialog says what. For example, being the only owner of a workspace with other people in it (make someone else an owner in Settings › People) or, on Lightwake Cloud, having a subscription that renews.',
          ],
        },
      },
    },
    contacto: {
      title: 'Contact',
      summary: 'Write to us if something does not work or something is missing.',
      articles: {},
    },
  },
};
