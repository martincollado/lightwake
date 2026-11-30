// SPDX-License-Identifier: AGPL-3.0-or-later
// E15 · Escuchar la línea de tiempo, listas laterales y detalle. El inglés (audioPlay.en.ts) se
// tipa desde esta forma, así que una clave que falte rompe la compilación.
export const audioPlayEs = {
  transport: {
    label: 'Reproducción',
    play: 'Reproducir',
    pause: 'Pausar',
    stop: 'Parar y volver al inicio',
    position: 'Posición en la línea de tiempo',
    positionHint: 'Pulsa en la regla para ir a ese punto.',
    follow: 'Seguir',
    followHint: 'La línea de tiempo se desplaza con el cabezal',
    modeLabel: 'Qué escuchar',
    modeLayers: 'Capas del proyecto',
    modeMix: 'Mezcla de referencia',
    loading: 'Cargando audio {done}/{total}…',
    nothing: 'Ningún clip tiene todavía un archivo de audio: no hay nada que reproducir.',
    partial: '{n} archivos de audio no se pudieron leer y se saltan.',
    failed: 'No se pudo cargar el audio.',
    mixMissing: 'La mezcla de referencia no se pudo cargar.',
  },
  track: {
    mute: 'Silenciar {lane}',
    solo: 'Solo {lane}',
    muteShort: 'M',
    soloShort: 'S',
  },
  listen: {
    play: 'Escuchar',
    stop: 'Parar',
    take: 'Escuchar esta toma',
    stopTake: 'Parar esta toma',
    noFile: 'Sin archivo de audio',
    noFileHint: 'Este elemento todavía no tiene un archivo de audio que escuchar.',
  },
  inspector: {
    title: 'Detalle',
    emptyTitle: 'Nada elegido',
    emptyBody:
      'Elige un clip de voz, un cue o un segmento de música para escucharlo y editarlo aquí.',
  },
  side: {
    label: 'Listas y mezcla',
  },
  record: {
    summary: '{sounds} sonidos en {shots} planos',
    summaryNoShots: '{sounds} sonidos',
    show: 'Ver la lista',
    hide: 'Ocultar la lista',
    filter: 'Filtrar sonidos',
    filterPlaceholder: 'Buscar sonido o plano',
    byShot: 'Por plano',
    byKind: 'Por tipo',
    view: 'Agrupar',
    noShot: 'Sin plano',
    noMatch: 'Ningún sonido coincide con la búsqueda.',
    kinds: {
      shot: 'Los pide el plano',
      cue: 'Cues que grabar',
      extra: 'Extras de la lista',
    },
    shotChip: 'Plano {code}',
  },
  reportPlay: {
    play: 'Escuchar la mezcla de referencia',
    stop: 'Parar la mezcla de referencia',
    none: 'Aún no hay archivo de audio de la mezcla de referencia: hoy el Mac solo sube su informe.',
  },
};
