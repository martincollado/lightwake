// SPDX-License-Identifier: AGPL-3.0-or-later
// «Mis sitios»: la lista de sitios de cada persona. El inglés (places.en.ts) se tipa desde esta
// forma.
export const placesPageEs = {
  title: 'Mis sitios',
  add: 'Añadir sitio',
  filterLabel: 'Filtrar por tipo',
  all: 'Todos',
  searchLabel: 'Buscar por nombre',
  onMap: 'En el mapa',
  addressSet: 'Dirección puesta',
  noAddress: 'Sin dirección',
  projects: { one: 'En {n} proyecto', other: 'En {n} proyectos' },
  unused: 'Sin usar todavía',
  menu: 'Acciones de {name}',
  edit: 'Editar',
  delete: 'Borrar',
  privacy:
    'Esta lista solo la ves tú. Un sitio se ve en un proyecto cuando lo pones en uno de sus planos.',
  loading: 'Cargando tus sitios…',
  loadFailed: 'No se pudieron cargar tus sitios.',
  retry: 'Reintentar',
  emptyTitle: 'Aún no tienes sitios',
  emptyBody:
    'Añade los lugares donde sueles rodar para ponerlos en un plano sin volver a escribirlos.',
  noMatch: 'Ningún sitio coincide.',
  clearFilters: 'Quitar el filtro',
  form: {
    createTitle: 'Añadir sitio',
    editTitle: 'Editar {name}',
    body: 'Con el nombre basta. Lo demás, cuando quieras.',
    name: 'Nombre',
    more: 'Más detalles',
    address: 'Dirección',
    place: 'Coordenadas o enlace del mapa',
    timezone: 'Zona horaria',
    access: 'Acceso y permisos de paso',
    notes: 'Notas y aparcamiento',
    cancel: 'Cancelar',
    save: 'Guardar',
    saving: 'Guardando…',
  },
  deleteTitle: '¿Borrar «{name}»?',
  deleteBody: 'Se quita de Mis sitios. Los proyectos donde ya está conservan su copia.',
  deleting: 'Borrando…',
  nameTaken: 'Ya tienes un sitio con ese nombre.',
  saveFailed: 'No se pudo guardar el sitio.',
  deleteFailed: 'No se pudo borrar el sitio.',
  saved: 'Sitio guardado.',
  deleted: 'Sitio borrado.',
  /** A site taken off its last shot: the project's copy goes; «My sites» keeps it. */
  leftProject: {
    one: '«{name}» también ha salido del proyecto.',
    other: '{n} sitios han salido también del proyecto.',
  },
  /** Undo refused: the site was edited or deleted since. */
  undoGone:
    'No se puede deshacer: ese sitio ha cambiado o ya no existe. Vuelve a elegirlo en el plano.',
  seeSites: 'Ver los sitios del proyecto',
};
