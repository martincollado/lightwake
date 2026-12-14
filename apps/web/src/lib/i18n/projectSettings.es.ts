// SPDX-License-Identifier: AGPL-3.0-or-later
// Ajustes del proyecto y estilo de viñetas (Pen E101a–E101e, M101).
export const projectSettingsEs = {
  crumb: 'Ajustes del proyecto',
  title: 'Ajustes del proyecto',
  subtitle: 'Lo que vale para todo «{title}»: con qué estilo salen sus viñetas.',
  saved: 'Guardado',
  savedAt: 'Guardado · {when}',
  dirty: 'Cambios sin guardar',
  section: 'Estilo de viñetas',
  explain:
    'Se añade al prompt de cada viñeta nueva de este proyecto, la pidas aquí, en el lienzo o desde Claude por el MCP. Las viñetas que ya existen no cambian.',
  inUse: 'En uso',
  changeInSettings: 'Cambiar en Ajustes del proyecto',
  sampleAlt: 'Muestra del estilo {name}',
  noSample: 'Sin muestra todavía',
  presets: {
    cinematic: {
      name: 'Cinematográfico',
      desc: 'Fotograma de película: luz motivada, poca profundidad de campo y grano fino.',
    },
    wireframe: {
      name: 'Wireframe',
      desc: 'Línea limpia en blanco y negro, figuras simples y flechas de movimiento. Para bloquear.',
    },
    comic: {
      name: 'Cómic',
      desc: 'Tinta firme, colores planos y sombras duras, como una viñeta de novela gráfica.',
    },
    charcoal: {
      name: 'Carboncillo',
      desc: 'Boceto suelto sobre papel, manchas de tono y contraste fuerte.',
    },
    watercolor: {
      name: 'Acuarela',
      desc: 'Aguadas suaves, bordes que se funden y una paleta apagada.',
    },
    custom: {
      name: 'Estilo propio',
      desc: 'Escribe cómo lo quieres. La IA te ayuda a dejarlo coherente.',
    },
  },
  addedTitle: 'Lo que se añade detrás del prompt de cada plano',
  addedNote:
    'Va en inglés porque el modelo responde mejor así. Las muestras de arriba se hicieron con este mismo texto y la misma escena.',
  ownLabel: 'Tu estilo',
  ownPlaceholder: 'Describe el estilo: luz, color, textura, época…',
  ownHelp: 'Escríbelo como lo dirías. {n} de {max} caracteres.',
  ownEmptyHint: 'Escribe primero cómo lo quieres: la IA parte de tu texto, no inventa un estilo.',
  improve: 'Mejorar con IA',
  improveCost: 'Mejorar con IA · ≈ {cost}',
  improving: 'Mejorando…',
  again: 'Otra propuesta',
  againCost: 'Otra propuesta · ≈ {cost}',
  proposal: 'Propuesta de la IA',
  proposalCost: 'Apuntado en Gasto · {cost}',
  proposalFree: 'Sin coste: la IA de esta instancia está apagada y devuelve tu texto tal cual.',
  proposalWhy:
    'La reescribe en inglés y fija paleta, luz y textura para que todos los planos salgan iguales.',
  use: 'Usar esta versión',
  discard: 'Descartar',
  save: 'Guardar estilo',
  saving: 'Guardando…',
  readOnly: 'Solo el propietario o un editor cambian el estilo.',
  errors: {
    generic: 'No se ha podido. Vuelve a probar en un momento.',
    saveFailed: 'No se ha guardado el estilo. Vuelve a probar.',
    unpriced:
      'El modelo del asistente es de pago y no tiene precio fijado en Ajustes › Asistente, así que no se envía. No se ha cobrado nada.',
    cap: 'El cupo de hoy del asistente está agotado. Puedes guardar tu texto tal cual.',
    off: 'El asistente está apagado en este espacio. Puedes guardar tu texto tal cual.',
    spend:
      'Tu permiso de gasto no deja más llamadas. Puedes guardar tu texto tal cual o pedir más tope en Ajustes › Gasto.',
    provider: 'La IA no ha respondido. No se ha cobrado nada; vuelve a probar en un momento.',
    customEmpty: 'Escribe tu estilo antes de guardarlo, o elige otro.',
  },
};
