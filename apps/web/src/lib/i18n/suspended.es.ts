// SPDX-License-Identifier: AGPL-3.0-or-later
// Cuenta o espacio suspendidos por un operador (ADR-054). Texto provisional: el dueño lo revisa.
export const suspendedEs = {
  account: {
    title: 'Cuenta suspendida',
    body: 'Un administrador ha suspendido esta cuenta. Tus datos se conservan, pero no puedes entrar por ahora.',
  },
  workspace: {
    title: 'Espacio suspendido',
    body: 'Un administrador ha suspendido este espacio. Sus datos se conservan, pero nadie puede entrar por ahora.',
  },
  contact: 'Si crees que es un error, escribe a {email}.',
  noContact: 'Si crees que es un error, ponte en contacto con quien administra esta instancia.',
  retry: 'Volver a intentar',
  signIn: 'Entrar con otra cuenta',
  switchTitle: 'Cambiar a otro espacio',
  suspendedTag: 'Suspendido',
  switchFailed: 'No se ha podido cambiar de espacio. Inténtalo de nuevo.',
};
