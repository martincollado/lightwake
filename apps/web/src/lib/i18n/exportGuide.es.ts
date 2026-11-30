// SPDX-License-Identifier: AGPL-3.0-or-later
// E16 · Guía de rodaje: tema, «Qué lleva» y vista previa en el móvil. Bloque propio del catálogo
// en español (la lengua fuente); el inglés (exportGuide.en.ts) se tipa desde esta forma. Se sirve
// con `exportGuideCopy(locale)` (exportGuide.ts), fuera de `Messages`.

export const exportGuideEs = {
  heading: 'Guía de rodaje para el móvil',
  intro:
    'Un solo fichero HTML que funciona sin cobertura: datos, viñetas y tipografías van dentro. Lo que marques como rodado se guarda en el móvil.',
  themeLabel: 'Tema',
  themeGroup: 'Tema de la guía',
  themeNames: {
    project: 'Del proyecto',
    neutral: 'Neutro',
    night: 'Noche',
    dawn: 'Amanecer',
  } as Record<string, string>,
  containsLabel: 'Qué lleva',
  contains: {
    shots: {
      one: '{n} plano',
      other: '{n} planos',
    },
    framedDetail: '{framed} con viñeta o fotograma de stock',
    unframedDetail: '{unframed} con el código en lugar de imagen',
    sun: 'Sol del día por localización y fechas de rodaje',
    sunMissing: 'Sin fechas de rodaje: la guía no lleva el sol',
    weather: 'Tiempo y mareas de los días elegidos',
    voice: 'Voz y momentos clave del montaje',
    checklists:
      '{sounds} sonidos que grabar · {permits} permisos · {before} puntos de «Antes de salir»',
    credits: 'Créditos: {n} fuentes y piezas con su licencia',
    creditsNone: 'Sin créditos registrados',
  },
  previewLabel: 'Vista previa · 390 px',
  previewLoading: 'Preparando la vista previa…',
  previewError: 'No se pudo preparar la vista previa.',
  previewStored: 'Guía guardada del {date}',
  previewBack: 'Volver a la vista actual',
  last: 'Última: {date}',
  lastNone: 'Aún no has generado ninguna',
  audioNone: 'Sin audio',
  audioNoneNote: 'Solo las fichas y la tira',
  audioEmbeddedNote: 'Un solo fichero',
  audioSeparateNote: 'Dos ficheros: el HTML y la mezcla',
};
