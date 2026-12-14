// SPDX-License-Identifier: AGPL-3.0-or-later
// Cuenta · borrar la cuenta. Bloque del catálogo en español (idioma de origen); `es.ts` lo monta
// como `accountDeletion`. Inglés: accountDeletion.en.ts, tipado con esta forma.

export const accountDeletionEs = {
  title: 'Borrar tu cuenta',
  body: 'Se borra al momento y no se puede deshacer.',
  open: 'Borrar mi cuenta…',
  dialogTitle: '¿Borrar tu cuenta?',
  checking: 'Comprobando qué hay que borrar…',
  loadFailed: 'No se ha podido comprobar. Inténtalo de nuevo.',
  goes: 'Se borran tu cuenta y tus sesiones, tus tokens y conexiones del MCP, tus conversaciones con el asistente, tus notas privadas y las invitaciones a tu correo.',
  deletesWorkspaces:
    'Eres la única persona de estos espacios, así que se borran enteros, con sus proyectos y ficheros:',
  stays:
    'En los espacios compartidos, lo que hiciste se queda para el resto: los proyectos y los comentarios, sin tu nombre. El registro de actividad se conserva sin tu correo.',
  retention:
    'Los ficheros se eliminan en las horas siguientes. Las copias de seguridad y lo que la ley obligue a conservar siguen los plazos de la política de privacidad.',
  confirmLabel: 'Escribe {email} para confirmar',
  confirm: 'Borrar mi cuenta para siempre',
  deleting: 'Borrando…',
  failed: 'No se ha podido borrar la cuenta. No se ha borrado nada.',
  unknown:
    'No sabemos si la cuenta se ha borrado: la sesión ha caducado o se ha perdido la conexión. Recarga la página y, si te lo pide, vuelve a entrar para comprobarlo.',
  blockedTitle: 'Antes de borrar la cuenta',
  blockers: {
    sole_owner:
      'Eres la única persona propietaria de «{workspace}» y hay más gente dentro. Haz propietaria a otra persona en Ajustes › Personas, o quita a las demás.',
    instance_workspace:
      '«{workspace}» es el espacio principal de esta instancia y hay otros espacios. Quien administra la instancia tiene que resolverlo.',
    subscription_active:
      '«{workspace}» tiene una suscripción que se renueva. Cancélala en Ajustes › Plan y facturación y vuelve aquí.',
    billing_unchecked:
      'No se ha podido comprobar la facturación, así que no se borra nada. Escribe a quien administra la instancia.',
    other: 'Hay algo pendiente en «{workspace}». Escribe a quien administra la instancia.',
  },
  goToTeam: 'Ir a las personas de «{workspace}»',
  contact: '¿Necesitas ayuda? Escribe a {email}.',
  deletedNotice: 'Tu cuenta se ha borrado.',
  makeOwner: {
    title: '¿Dar a {name} el rol de propietario?',
    body: 'Tendrá todo el control del espacio: personas, ajustes y proyectos. Desde esta pantalla no se le puede quitar después.',
    confirm: 'Dar el rol de propietario',
  },
};
