// SPDX-License-Identifier: AGPL-3.0-or-later
// Cuenta: what belongs to the person, not to the workspace (profile, preferences, notifications,
// MCP tokens). Block of the Spanish catalogue (the source language); `es.ts` mounts it as
// `account`. English: account.en.ts, typed from this shape.

export const accountEs = {
  title: 'Cuenta',
  breadcrumb: 'Cuenta',
  intro: 'Lo tuyo, no del espacio: tu perfil, tus preferencias, tus avisos y tus tokens del MCP.',
  sections: 'Secciones de la cuenta',
  back: 'Volver a Cuenta',
  groups: { you: 'Tú', connect: 'Conexiones' },
  nav: { profile: 'Perfil', preferences: 'Preferencias' },
  profile: {
    title: 'Perfil',
    body: 'Quién eres en Lightwake. Viene de la cuenta con la que entras.',
    name: 'Nombre',
    email: 'Correo',
    photo: 'Foto',
    fromGoogle: 'El nombre, el correo y la foto vienen de tu cuenta de Google: se cambian allí.',
    noPhoto: 'Sin foto: se muestran tus iniciales.',
  },
  preferences: {
    title: 'Preferencias',
    body: 'El idioma y el tema de la aplicación. Solo cambian lo que ves tú, en cualquier dispositivo.',
  },
  data: {
    title: 'Borrar tu cuenta',
    body: 'Todavía no se puede borrar desde la aplicación. El procedimiento para pedirlo está en la política de privacidad.',
    link: 'Leer la política de privacidad',
    noPolicy: 'Pídelo a la persona que administra esta instancia.',
  },
};
