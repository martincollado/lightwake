// SPDX-License-Identifier: AGPL-3.0-or-later
// Archivar, recuperar y borrar un proyecto (Pen E111a–E111e, M111a–M111b).
export const projectDeletionEs = {
  section: 'Archivar o borrar',
  menu: 'Más acciones de «{title}»',
  settings: 'Ajustes del proyecto',
  archive: 'Archivar',
  archiving: 'Archivando…',
  archiveTitle: 'Archivar el proyecto',
  archiveBody:
    'Sale de tu lista y no cuenta para tu plan. No se pierde nada: lo recuperas cuando quieras desde Proyectos › Archivados.',
  recover: 'Recuperar',
  recovering: 'Recuperando…',
  recoverTitle: 'Recuperar el proyecto',
  recoverBody: 'Está archivado. Al recuperarlo vuelve a tu lista tal como estaba.',
  archivedToast: '«{title}» está archivado.',
  undo: 'Deshacer',
  archivedToday: 'Archivado hoy',
  archivedOn: 'Archivado el {date}',
  archivedNote:
    'Los proyectos archivados no cuentan para tu plan. Al recuperar uno vuelve tal como estaba.',
  planFull:
    'Tu plan ya tiene todos los proyectos activos que permite. Archiva o borra otro para recuperar este.',
  deleteTitle: 'Borrar el proyecto',
  deleteBody:
    'Se borra al momento, con todo lo que tiene dentro, y no se puede deshacer. Solo puede hacerlo el dueño del espacio.',
  deleteOpen: 'Borrar proyecto…',
  ownerOnly: 'Puedes archivar este proyecto. Borrarlo solo puede hacerlo el dueño del espacio.',
  dialogTitle: '¿Borrar «{title}»?',
  checking: 'Comprobando qué hay que borrar…',
  checkFailed: 'No se ha podido comprobar qué hay dentro.',
  goes: {
    line: 'Se borran {list}.',
    shotsWithFrames: { one: 'su plano con sus viñetas', other: 'sus {n} planos con sus viñetas' },
    shots: { one: 'su plano', other: 'sus {n} planos' },
    script: 'el guion',
    voices: 'las voces',
    montage: 'el montaje',
    permits: 'los permisos',
    people: 'las personas',
    files: { one: '{n} archivo', other: '{n} archivos' },
    empty: 'Aún está vacío: solo se borra el proyecto.',
  },
  shareStops: {
    one: 'El enlace que compartiste con el cliente deja de funcionar.',
    other: 'Los {n} enlaces que compartiste dejan de funcionar.',
  },
  stays:
    'Se quedan en tu espacio los sitios de «Mis sitios», el material y los locutores. Lo gastado en IA sigue contando en su mes.',
  insteadArchive: '¿Solo quieres quitarlo de la lista? Archívalo y podrás recuperarlo.',
  confirmLabel: 'Escribe {title} para confirmar',
  confirm: 'Borrar para siempre',
  deleting: 'Borrando…',
  generating: {
    one: 'Hay {n} viñeta o voz generándose en este proyecto. Espera a que termine para borrarlo: ya está pagada.',
    other:
      'Hay {n} viñetas o voces generándose en este proyecto. Espera a que terminen para borrarlo: ya están pagadas.',
  },
  seeGenerating: 'Ver qué se está generando',
  failed: 'No se ha borrado nada. Comprueba tu conexión y vuelve a intentarlo.',
  unsure:
    'No sabemos si se ha borrado: se perdió la conexión. Vuelve a intentarlo y, si ya no está, te lo diremos.',
  retry: 'Volver a intentarlo',
  goneTitle: 'Este proyecto ya no existe',
  goneBody: 'Lo ha borrado el dueño del espacio.',
  goToProjects: 'Ir a Proyectos',
};
