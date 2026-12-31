// SPDX-License-Identifier: AGPL-3.0-or-later
// Borrados con instantánea automática (ADR-036). El inglés (deletes.en.ts) se tipa desde esta
// forma, así que una clave que falte rompe la compilación.
export const deletesEs = {
  action: 'Borrar',
  confirm: 'Borrar',
  deleting: 'Borrando…',
  failed: 'No se pudo borrar.',
  snapshotNote:
    'Antes se guarda una instantánea automática del proyecto («auto: …»). El propietario puede deshacerlo restaurando esa instantánea en Instantáneas: vuelven las viñetas, los usos de stock, los comentarios del cliente y las tomas vinculadas. Los ficheros originales no se borran.',
  kinds: {
    shots: {
      title: 'Borrar el plano {name}',
      body: 'Se borran el plano, sus viñetas, su equipo y sus vínculos. Las tomas se quedan, sin plano. Los planos siguientes de la parte se renumeran.',
    },
    parts: {
      title: 'Borrar la parte {name}',
      body: 'Se borra la parte y su nodo en el lienzo. Los números de las demás partes no cambian.',
      bodyWithShots:
        'La parte tiene {n} planos y se borran con ella: sus viñetas, su equipo y sus vínculos. Las tomas se quedan, sin plano.',
    },
    locations: {
      title: 'Borrar el sitio {name}',
      body: 'Se borra el sitio. Los planos que lo usan se quedan, sin ese sitio.',
    },
    permits: {
      title: 'Borrar el permiso {name}',
      body: 'Se borra el permiso. Los planos que lo necesitan se quedan, sin él.',
    },
    people: {
      title: 'Borrar a {name}',
      body: 'Se borra la persona. Los planos en los que sale se quedan, sin ella.',
    },
    documents: {
      title: 'Borrar el texto {name}',
      body: 'Se borra el texto y su nodo en el lienzo.',
    },
  },
};
