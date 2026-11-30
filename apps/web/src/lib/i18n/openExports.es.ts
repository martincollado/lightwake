// SPDX-License-Identifier: AGPL-3.0-or-later
// E16 · Exportaciones abiertas: JSON Canvas y OpenTimelineIO. Bloque propio del catálogo en
// español (la lengua fuente); el inglés (openExports.en.ts) se tipa desde esta forma. Se sirve
// con `openExportsCopy(locale)` (openExports.ts), fuera de `Messages`.

export const openExportsEs = {
  title: 'Formatos abiertos',
  intro:
    'Dos copias para llevarte el proyecto a otras herramientas. Se generan al momento desde los datos actuales y no se guardan.',
  canvas: {
    title: 'Lienzo (JSON Canvas)',
    body: 'El lienzo como fichero .canvas, que abre Obsidian y otros lectores: los planos son notas con código, qué y realidad, las partes son grupos y las imágenes apuntan a assets/<id>. Solo es la disposición; los datos siguen en el proyecto.',
    download: 'Descargar .canvas',
  },
  otio: {
    title: 'Montaje (OpenTimelineIO)',
    body: 'El animatic como fichero .otio para DaVinci Resolve y otros editores: una pista de vídeo con los planos y pistas de audio de voz, música y sonidos, a los fotogramas del proyecto. Los medios se enlazan por nombre.',
    download: 'Descargar .otio',
  },
};
