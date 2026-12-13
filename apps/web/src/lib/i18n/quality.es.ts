// SPDX-License-Identifier: AGPL-3.0-or-later
// Valoración, detalles y guardarraíles del asistente, y «Calidad y trazas» de Ajustes (Pen E92,
// M92). Frases en minúscula inicial de frase, aunque otras etiquetas del panel vayan en mayúsculas.
// El inglés (quality.en.ts) se tipa desde esta forma.
export const qualityEs = {
  feedback: {
    group: 'Valorar la respuesta',
    question: '¿Te ha servido?',
    up: 'Me ha servido',
    down: 'No me ha servido',
    saving: 'Guardando…',
    thanks: 'Gracias',
    error: 'No se ha podido guardar tu valoración.',
    retry: 'Reintentar',
    offline: 'Sin conexión: ahora no puedes valorar.',
    clearHint: 'Pulsa el pulgar marcado para quitar la valoración.',
    note: {
      title: '¿Qué faltó?',
      optional: 'Opcional',
      label: 'Qué faltó en la respuesta',
      placeholder: 'Una frase basta',
      counter: '{n}/{max}',
      send: 'Enviar',
      later: 'Ahora no',
      yours: 'Tu comentario: «{note}»',
    },
  },
  details: {
    menu: 'Más acciones de la respuesta',
    open: 'Detalles',
    title: 'Detalles de la respuesta',
    close: 'Cerrar',
    specialist: 'Especialista',
    model: 'Modelo',
    tokens: 'Tokens',
    cost: 'Coste',
    time: 'Hora',
    trace: 'Traza',
    tokensValue: '{n} tokens',
    noPrice: 'sin precio fijado',
    unknown: 'no consta',
    lens: 'Ver traza en Lens',
    lensNote: 'Se abre en una pestaña nueva. Solo la ves tú, como propietario.',
    copyTrace: 'Copiar el identificador de la traza',
    copiedTrace: 'Identificador copiado',
    copyByHand: 'Cópialo a mano',
  },
  guardrail: {
    notSent: 'No enviado',
    blockedSecrets:
      'Esta petición se ha bloqueado: parece contener una clave o un token. Quítalo y vuelve a intentarlo.',
    blockedOther:
      'Esta petición se ha bloqueado por una regla de seguridad del asistente. Cámbiala y vuelve a intentarlo.',
    blockedUnknown: 'Una regla de seguridad bloqueó esta petición y no se envió.',
    edit: 'Editar el mensaje',
    failed: 'No se ha podido revisar tu petición, así que no se ha enviado. Inténtalo de nuevo.',
    retry: 'Reintentar',
    askBlocked:
      'Esta petición se ha bloqueado: parece contener una clave o un token. Quítalo y vuelve a intentarlo.',
    askFailed: 'No se ha podido revisar tu petición, así que no se ha enviado. Inténtalo de nuevo.',
  },
  masked: {
    explain: 'La instancia protege los datos personales y lo ha sustituido en el texto.',
    explainSecret: 'La instancia no deja pasar claves ni tokens y lo ha sustituido en el texto.',
    named: 'Dato oculto: {what}',
    kinds: {
      email: {
        chip: 'email oculto',
        what: 'correo electrónico',
        title: 'Correo electrónico oculto',
      },
      phone: { chip: 'teléfono oculto', what: 'teléfono', title: 'Teléfono oculto' },
      dni: {
        chip: 'DNI oculto',
        what: 'documento de identidad',
        title: 'Documento de identidad oculto',
      },
      iban: { chip: 'IBAN oculto', what: 'cuenta bancaria', title: 'Cuenta bancaria oculta' },
      card: { chip: 'tarjeta oculta', what: 'tarjeta de pago', title: 'Tarjeta de pago oculta' },
      secret: { chip: 'clave oculta', what: 'clave o token', title: 'Clave o token oculto' },
      other: { chip: 'dato oculto', what: 'dato personal', title: 'Dato oculto' },
    },
    briefNotice:
      'Se ha ocultado en el texto: {what}. No se copia a ningún campo: escríbelo tú después de aceptar.',
    briefJoin: ', ',
  },
  settings: {
    title: 'Calidad y trazas',
    traces: 'Trazas',
    tracesOn: 'Activas',
    tracesOff: 'Apagadas',
    tracesOnBody:
      'Cada respuesta guarda su traza para poder revisarla. Lo gestiona la instancia: aquí no se enciende ni se apaga.',
    tracesOffBody:
      'La instancia no guarda trazas. El asistente funciona igual, pero no hay traza que revisar. Lo cambia quien administra la instancia.',
    week: 'Últimos {n} días',
    useful: 'Útiles',
    notUseful: 'No útiles',
    summary: '{pct} % útiles. {rated} de {answers} respuestas valoradas; el resto, sin valorar.',
    none: 'Aún no hay valoraciones esta semana. Salen aquí cuando alguien pulsa un pulgar en una respuesta.',
    noData: 'Sin datos: sin trazas, las valoraciones no llegan a Lens.',
    openLens: 'Abrir Lens',
    noLens: 'Lens no está configurado en esta instancia, así que no hay enlace que abrir.',
    ownerNote: 'Trazas, costes y valoraciones con detalle, en Lens. Solo propietario.',
    failed: 'No se ha podido leer el estado de las trazas.',
    retry: 'Reintentar',
    instructions: {
      title: 'Instrucciones gestionadas',
      litellm: 'Gestionadas en LiteLLM',
      lightwake: 'Gestionadas en Lightwake',
      litellmBody:
        'Las instrucciones de cada especialista las sirve LiteLLM. Se editan allí; en Lightwake solo se leen. Esta fila solo la ves como propietario.',
      lightwakeBody:
        'Las instrucciones de cada especialista vienen con Lightwake: la instancia no las sirve desde LiteLLM. Esta fila solo la ves como propietario.',
    },
  },
};
