// SPDX-License-Identifier: AGPL-3.0-or-later
// E97a/E97b/E97c · «Normativa de dron (Aerset)» en la ficha del sitio y del plano: lo que Aerset
// dice de volar un dron en ese punto ese día, con sus fuentes, y los estados cuando no hay dato.
// El inglés (droneBriefing.en.ts) se tipa desde aquí.
export const droneBriefingEs = {
  heading: 'Normativa de dron · Aerset',
  summary: '{requirements} · {zones} · {notams}',
  requirements: { one: '{n} requisito', other: '{n} requisitos' },
  zones: { one: '{n} zona UAS', other: '{n} zonas UAS' },
  notams: { one: '{n} NOTAM ese día', other: '{n} NOTAM ese día' },
  zonesLabel: 'Zonas UAS',
  requirementsLabel: 'Requisitos',
  deadline: '{authority} · antes del {date}',
  leadTime: '{authority} · {days} días antes',
  standing: '{authority}',
  late: 'Fuera de plazo · el límite era el {date}',
  more: { one: '+ {n} más', other: '+ {n} más' },
  moreZones: '+ {n} más',
  rows: {
    notam: 'NOTAM',
    frequency: 'Frecuencia',
    weather: 'Meteo',
    aerodrome: 'Aeródromo',
    assumption: 'Supuesto',
  },
  notamCount: { one: '{n} activo ese día', other: '{n} activos ese día' },
  weatherOk: 'Sin avisos para volar',
  aerodromeAt: '{name} · a {km} km',
  aerodromeKm: 'El más cercano, a {km} km',
  noAerodrome: 'Ninguno a menos de 30 km',
  assumption: '{height} m de altura · entorno {environment}',
  environments: {
    URBAN: 'urbano',
    RURAL: 'rural',
    COASTAL: 'costero',
    INDUSTRIAL: 'industrial',
    PROTECTED_NATURAL: 'espacio natural',
  },
  sectionOff: {
    unavailable: 'Aerset no pudo consultarlo ahora',
    provider_unavailable: 'La fuente no tiene datos',
    beyond_forecast_horizon: 'Sin previsión todavía para ese día',
    zones_unavailable: 'Calculado sin las zonas UAS: compruébalas en el visor de ENAIRE',
  },
  checkedAt: 'Consultado el {date}, {time}',
  stale: 'Puede haber cambiado desde entonces: lo actualiza quien edita.',
  todayDefault: 'El proyecto no tiene fechas de rodaje: es la normativa de hoy.',
  viewer: 'Ver en el visor de ENAIRE',
  refresh: 'Actualizar (gasta 1 del cupo)',
  refreshing: 'Consultando a Aerset…',
  refreshFailed: 'No se ha podido actualizar. Vuelve a intentarlo en un momento.',
  addCoordinates: 'Añadir coordenadas',
  changeKey: 'Cambiar la clave en Integraciones',
  states: {
    no_coordinates: {
      badge: 'Sin coordenadas',
      body: 'Sin coordenadas no hay normativa: Aerset la calcula para un punto. Añádelas en la ficha del sitio.',
    },
    not_consulted: {
      badge: 'Sin consultar',
      body: 'Nadie ha consultado todavía la normativa de este sitio para esta fecha. Cada consulta gasta del cupo de Aerset del espacio, así que la hace quien edita al abrir la ficha.',
    },
    past_date: {
      badge: 'Fecha pasada',
      body: 'Aerset consulta desde ayer hasta dentro de un año. Para un día de rodaje ya pasado no hay consulta nueva.',
    },
    out_of_range: {
      badge: 'Fuera de alcance',
      body: 'Aerset consulta desde ayer hasta dentro de un año. Elige una fecha dentro de ese margen.',
    },
    key_rejected: {
      badge: 'Clave rechazada',
      body: 'Aerset no acepta la clave guardada: puede estar revocada o ser de alguien que ya no está en el estudio.',
      viewerNote: 'La clave la cambia el propietario del espacio.',
    },
    quota_exhausted: {
      badge: 'Cupo del mes agotado',
      body: 'El estudio ha gastado este mes todos los briefings de su plan de Aerset. Vuelve a haber cupo el día 1, o con un plan mayor en Aerset.',
    },
    rate_limited: {
      badge: 'Aerset pide esperar',
      body: 'Se han hecho muchas consultas con esta clave en el último minuto. Vuelve a abrir la ficha en un momento.',
    },
    unavailable: {
      badge: 'Aerset no contesta',
      body: 'No hemos podido consultar la normativa ahora. El resto de la ficha no depende de esto; se vuelve a pedir al abrirla.',
    },
  },
};
