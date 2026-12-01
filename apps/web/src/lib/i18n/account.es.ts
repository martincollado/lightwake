// SPDX-License-Identifier: AGPL-3.0-or-later
// Cuenta: what belongs to the person, not to the workspace (profile, preferences, notifications,
// MCP tokens). Block of the Spanish catalogue (the source language); `es.ts` mounts it as
// `account`. English: account.en.ts, typed from this shape.

export const accountEs = {
  title: 'Cuenta',
  breadcrumb: 'Cuenta',
  intro: 'Lo tuyo: perfil, preferencias, avisos, conexiones y plan.',
  sections: 'Secciones de la cuenta',
  back: 'Volver a Cuenta',
  groups: { you: 'Lo tuyo' },
  nav: { profile: 'Perfil', preferences: 'Preferencias' },
  profile: {
    title: 'Perfil',
    body: 'Tu nombre y tu correo vienen de tu cuenta de Google. Aquí no se editan.',
    name: 'Nombre',
    email: 'Correo',
    photo: 'Foto',
    noPhoto: 'Sin foto: se muestran tus iniciales.',
  },
  preferences: {
    title: 'Preferencias',
    body: 'El idioma y el tema de la aplicación. Solo cambian lo que ves tú, en cualquier dispositivo.',
    languageHint: 'El idioma de los menús y los textos de Lightwake.',
    themeHint: 'Claro, oscuro o el que use tu sistema.',
    themeSystem: 'Sistema',
    projectNote:
      'El idioma de los textos del proyecto (guion, guía de rodaje) se elige en cada proyecto.',
  },
  data: {
    title: 'Borrar tu cuenta',
    body: 'Pronto podrás borrar tu cuenta desde aquí. Hasta entonces, escribe a {email} desde el correo de tu cuenta y lo gestionamos.',
    bodyNoContact:
      'Pronto podrás borrar tu cuenta desde aquí. Hasta entonces, pídeselo a quien administra esta instancia desde el correo de tu cuenta.',
    link: 'Leer la política de privacidad',
  },
};
