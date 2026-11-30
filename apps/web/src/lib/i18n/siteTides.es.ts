// SPDX-License-Identifier: AGPL-3.0-or-later
// E11 · La marea en la ficha del sitio: pleamares y bajamares de un día (predicción de tabla del
// IHM) y los estados honestos cuando no hay cifra. El inglés (siteTides.en.ts) se tipa desde aquí.
export const siteTidesEs = {
  heading: 'Marea',
  high: 'Pleamar',
  low: 'Bajamar',
  height: '{height} m',
  stationNearest: 'Puerto de {name}, a {km} km del sitio',
  stationNearestUnknown: 'Puerto de {name}, el más cercano al sitio',
  stationAssigned: 'Puerto de {name}, asignado a este sitio',
  stationAssignedAway: 'Puerto de {name}, asignado a este sitio (a {km} km)',
  prediction:
    'Predicción de la tabla del IHM, no una medición. Las alturas son sobre el cero de la tabla del puerto: compruébala antes de depender de ella.',
  curveNote:
    'Curva aproximada: une las marcas de la tabla con un coseno. Entre la primera y la última marca del día; no es una medición.',
  curveLabel: 'Curva aproximada de la marea del día, con {n} marcas',
  loading: 'Consultando la tabla de mareas…',
  checkTag: 'Compruébalo',
  check: {
    no_coordinates:
      'Sin coordenadas ni puerto asignado no hay marea. Compruébalo en la tabla de mareas.',
    no_port_nearby:
      'No hay ningún puerto de la tabla del IHM cerca de este sitio. Compruébalo en la tabla de mareas.',
    unknown_station:
      'El puerto asignado a este sitio no está en la lista del IHM. Compruébalo en la tabla de mareas.',
    unconfigured:
      'No hay fuente de mareas conectada, o aún no hay datos guardados para este día. Compruébalo en la tabla de mareas.',
    unavailable: 'La fuente de mareas no responde ahora. Compruébalo en la tabla de mareas.',
    no_data: 'La fuente no tiene tabla de mareas para este día. Compruébalo en la tabla de mareas.',
    failed: 'No se pudo consultar la marea. Compruébalo en la tabla de mareas.',
  },
};
