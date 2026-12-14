// SPDX-License-Identifier: AGPL-3.0-or-later
// F5b · Ajustes → Integraciones → «Claves para otros productos»: las claves de espacio que la
// propietaria o el propietario da a otro producto (Aerset) para crear proyectos desde un brief.
// Bloque en español; la forma del inglés sale de aquí.

export const spaceKeysEs = {
  title: 'Claves para otros productos',
  intro:
    'Una clave deja que otro producto, como Aerset, cree proyectos en este espacio a partir de un brief. Solo crea proyectos nuevos: no lee nada de lo que ya tienes. Solo la propietaria o el propietario las gestiona.',
  createTitle: 'Crear una clave',
  name: 'Nombre',
  namePlaceholder: 'Aerset',
  quota: 'Proyectos al mes',
  create: 'Crear clave',
  listTitle: 'Claves de este espacio',
  activeCount: { one: '{n} activa', other: '{n} activas' },
  colName: 'Nombre',
  colPrefix: 'Prefijo',
  colQuota: 'Cupo del mes',
  colLastUsed: 'Último uso',
  quotaOf: '{used} de {limit}',
  resetsOn: 'Se renueva el {date}',
  neverUsed: 'Nunca',
  usedOn: '{date}',
  revoke: 'Revocar',
  revokeLabel: 'Revocar la clave {name}',
  revokeConfirm:
    'La clave «{name}» dejará de funcionar ahora mismo y el otro producto no podrá crear más proyectos con ella. Los proyectos que ya creó se quedan.',
  revokeKey: 'Revocar clave',
  cancel: 'Cancelar',
  freshTitle: 'Clave «{name}» creada',
  freshBody: 'Pégala en Aerset ahora: no se vuelve a mostrar. Si la pierdes, revócala y crea otra.',
  keyField: 'Clave',
  copyKey: 'Copiar clave',
  copied: 'Copiada',
  copyByHand: 'Cópiala a mano',
  done: 'Lo he guardado',
  emptyTitle: 'Todavía no hay claves',
  emptyBody: 'Crea una para conectar Aerset con este espacio.',
  tooManyTitle: 'Ya hay diez claves activas',
  tooMany: 'Revoca alguna que no uses para crear otra.',
};
