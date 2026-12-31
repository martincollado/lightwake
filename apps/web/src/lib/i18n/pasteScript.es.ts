// SPDX-License-Identifier: AGPL-3.0-or-later
// «Pegar el guion» on the texts page. Spanish (source); `es.ts` mounts it as `pasteScript`.
// English: pasteScript.en.ts, typed from this shape.

export const pasteScriptEs = {
  open: 'Pegar el guion entero',
  title: 'Pegar el guion',
  script: 'Tu guion',
  help: 'Separa los bloques con una línea en blanco. El reparto cambia mientras escribes. Empieza un párrafo con «V3:» para mandarlo a ese bloque.',
  preview: 'Así queda repartido',
  previewEmpty: 'Pega tu guion para ver cómo queda.',
  loading: 'Cargando los bloques…',
  loadFailed: 'No se han podido cargar los bloques.',
  retry: 'Reintentar',
  seconds: '{n} s de audio',
  isNew: 'Bloque nuevo',
  skippedHasText: 'No se pone: ya tiene texto',
  skippedRepeated: 'No se pone: otro párrafo ya va a este bloque',
  stillEmpty: 'Sin texto todavía',
  locked: {
    one: '{codes} ya tiene texto y no cambia.',
    other: '{codes} ya tienen texto y no cambian.',
  },
  lockedMany: {
    one: '{n} bloque ya tiene texto y no cambia.',
    other: '{n} bloques ya tienen texto y no cambian.',
  },
  audioSafe: 'Los audios no se tocan.',
  apply: { one: 'Poner texto en {n} bloque', other: 'Poner texto en {n} bloques' },
  applying: 'Poniendo el texto…',
  done: { one: 'Texto puesto en {n} bloque.', other: 'Texto puesto en {n} bloques.' },
  changed:
    'Los bloques han cambiado mientras escribías. No se ha guardado nada: revisa el reparto y vuelve a intentarlo.',
  stale:
    'Alguien ha cambiado un bloque mientras tanto. No se ha guardado nada: revisa el reparto y vuelve a intentarlo.',
  failed: 'No se ha podido guardar. Tu texto sigue aquí: vuelve a intentarlo.',
  forbidden: 'No tienes permiso para escribir en este proyecto. No se ha guardado nada.',
  discardTitle: '¿Descartar el guion pegado?',
  discard: 'Descartar',
  keep: 'Seguir editando',
};
