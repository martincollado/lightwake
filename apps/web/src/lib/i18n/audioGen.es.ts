// SPDX-License-Identifier: AGPL-3.0-or-later
// Fase 5 · Generar música y efectos de sonido desde Sonido. El inglés (audioGen.en.ts) se tipa
// desde esta forma, así que una clave que falte rompe la compilación.
export const audioGenEs = {
  music: {
    open: 'Generar música',
    title: 'Generar música',
    intro:
      'Se crea una pieza nueva en este proyecto. La que ya está activa no se toca: la escuchas y la activas tú. Antes de generar verás el coste y tendrás que aprobarlo.',
    provider: 'Proveedor',
    providers: {
      lyria: 'Lyria (Vertex)',
      elevenlabs: 'ElevenLabs',
    },
    prompt: 'Cómo debe sonar',
    promptHint:
      'Parte de la visión y el estilo del proyecto. Edítalo: la música se juzga por el oído.',
    duration: 'Duración (s)',
    durationHint: 'Entre 3 y 600 segundos.',
    lyriaClip:
      'Lyria hace un único fragmento instrumental de unos 30 segundos; no se puede elegir la duración.',
    lyriaEnglish:
      'Lyria entiende mejor el inglés (EE. UU.). Tu texto parece estar en español: tradúcelo si el resultado no se parece a lo que buscas.',
    instrumental: 'Solo instrumental',
    name: 'Nombre de la pieza',
    namePlaceholder: 'Se usará un nombre automático si lo dejas vacío',
    realFirst:
      'La música que mejor suena suele ser la que eliges o grabas tú. Esto es una alternativa para probar, no el final.',
    estimate: 'Calcular coste',
    estimating: 'Calculando…',
    target: 'Pista de música',
    done: 'Música generada: está como pieza nueva, sin activar.',
    doneActive: 'Música generada y activada, porque el proyecto no tenía ninguna.',
  },
  sfx: {
    open: 'Generar efecto',
    title: 'Generar efecto de sonido',
    intro:
      'El efecto se guarda como candidato de este cue. No sustituye al archivo del cue hasta que pulses «Usar este».',
    prompt: 'Qué debe sonar',
    duration: 'Duración (s)',
    durationHint: 'Entre 0,5 y 30 segundos; por defecto, lo que dura el cue.',
    recordFirst:
      'Mejor grabarlo de verdad: ponle el DJI Mic y captura el sonido real en el sitio. El generado es el plan B.',
    fakeWarning:
      'Los sonidos de niños y de gente suenan falsos al generarlos. Para esos, graba el real.',
    target: 'Cue',
    done: 'Efecto generado: escúchalo y pulsa «Usar este» si te sirve.',
  },
  noKey: 'Pon tu clave de ElevenLabs en Ajustes',
  noKeyLink: 'Abrir Ajustes',
  needsVertex: 'Lyria solo funciona cuando la instancia usa Vertex AI.',
  needsViewer: 'Tu rol no permite generar.',
  errors: {
    prompt: 'Escribe cómo debe sonar.',
    seconds: 'La duración no es válida para este modelo.',
    provider: 'Elige un proveedor disponible.',
    estimateFailed: 'No se pudo calcular el coste. No se ha gastado nada.',
    approveFailed: 'No se pudo aprobar.',
    runFailed: 'La generación falló. Mira Gasto para ver qué se registró.',
  },
  approved: {
    title: 'Aprobado, falta generar',
    body: 'Aprobado por {cost}. Aún no se ha enviado nada: pulsa «Generar ahora» cuando quieras.',
    networkOff: 'Esta instancia no permite llamadas de IA hacia fuera: no se puede generar.',
    discard: 'Descartar',
    run: 'Generar ahora · {cost}',
    running: 'Generando…',
    runningHint: 'Puede tardar uno o dos minutos. No cierres esta página.',
    seeSpend: 'Ver gasto',
  },
  versions: {
    title: 'Versiones de la música',
    empty: 'Todavía no hay piezas. Genera una o sube un archivo.',
    active: 'Activa',
    activate: 'Activar',
    activating: 'Activando…',
    generated: 'Generada',
    noAudio: 'Sin archivo de audio',
    listen: 'Escuchar {name}',
    stop: 'Parar {name}',
    activated: 'Pieza activada.',
  },
  cueVersions: {
    title: 'Efectos generados',
    empty: 'Aún no hay efectos generados para este cue.',
    inUse: 'En uso',
    use: 'Usar este',
    using: 'Aplicando…',
    version: 'Candidato {n}',
    listen: 'Escuchar candidato {n}',
    used: 'El cue usa ahora ese efecto.',
  },
};
