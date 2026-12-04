// SPDX-License-Identifier: AGPL-3.0-or-later
// Cuenta → Soporte (E103a–c, M103a/c): what the person wrote to support and the answers.
export const supportEs = {
  title: 'Soporte',
  intro:
    'Lo que has escrito al equipo de soporte y lo que te han contestado. Solo lo leéis tú y ese equipo: nadie más de tu espacio lo ve.',
  phoneIntro: 'Solo lo leéis tú y el equipo de soporte.',
  write: 'Escribir a soporte',
  back: 'Mis consultas',
  footnote:
    'Cuando te contesten te avisamos en la campana y por correo. Si respondes a una consulta resuelta, se vuelve a abrir.',
  columns: { ticket: 'Consulta', kind: 'Tipo', status: 'Estado', activity: 'Última actividad' },
  kinds: { problem: 'Algo no funciona', idea: 'Una idea', question: 'Una pregunta' },
  shortKinds: { problem: 'Algo no funciona', idea: 'Idea', question: 'Pregunta' },
  badges: {
    answered: 'Te han contestado',
    in_progress: 'En curso',
    new: 'Recibida',
    resolved: 'Resuelta',
  },
  unread: 'Respuesta sin leer',
  empty: {
    title: 'Aún no has escrito a soporte',
    body: 'Si algo no funciona, tienes una idea o una duda, escríbenos: te contestamos aquí, en la campana y por correo.',
  },
  noDesk: {
    title: 'Esta instancia no tiene soporte en el estudio',
    withEmail: 'Escribe a {email} con lo que intentabas hacer y lo que ha pasado.',
    withoutEmail:
      'Cuéntaselo a quien administra esta instancia, con lo que intentabas hacer y lo que ha pasado.',
  },
  form: {
    title: 'Nueva consulta',
    intro: 'Cuéntanos qué pasa. Te contestamos aquí y te avisamos en la campana.',
    kind: '¿Qué es?',
    subject: 'Asunto',
    body: 'Mensaje',
    bodyPlaceholder: 'Qué intentabas hacer, qué ha pasado y, si puedes, en qué pantalla.',
    context: 'Con tu mensaje va esto, para no tener que preguntártelo:',
    page: 'Página',
    workspace: 'Espacio',
    role: 'Tu papel',
    noPage: 'ninguna',
    send: 'Enviar',
    sending: 'Enviando…',
    cancel: 'Cancelar',
  },
  thread: {
    opened: '{kind} · abierta el {date}',
    openedFrom: '{kind} · abierta el {date} desde {path}',
    you: 'Tú',
    today: 'hoy',
    staff: 'Soporte de Lightwake',
    replyLabel: 'Tu respuesta',
    replyPlaceholder: 'Escribe tu respuesta…',
    send: 'Enviar respuesta',
    sending: 'Enviando…',
    reopenHint: 'Si la consulta ya está resuelta, al responder se vuelve a abrir.',
    notFound: 'Esta consulta no existe o no es tuya.',
  },
  errors: {
    generic: 'No se ha podido enviar. Inténtalo de nuevo.',
    empty: 'Escribe algo antes de enviar.',
    unavailable: 'Esta instancia no tiene soporte en el estudio.',
  },
};
