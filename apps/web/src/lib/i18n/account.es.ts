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
  nav: { profile: 'Perfil', preferences: 'Preferencias', plan: 'Plan y facturación' },
  profile: {
    title: 'Perfil',
    body: 'Tu nombre y tu correo vienen de tu cuenta de Google. Aquí no se editan.',
    name: 'Nombre',
    email: 'Correo',
    roleInWorkspace: '{role} del espacio {workspace}',
    fromGoogle: 'Vienen de tu cuenta de Google',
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
  },
  billing: {
    title: 'Plan y facturación',
    body: 'Tu plan de Lightwake Cloud, lo que usas y los créditos de IA. Solo lo ve el dueño del espacio.',
    loading: 'Cargando tu plan…',
    error: {
      generic: 'Algo ha fallado. Inténtalo de nuevo.',
      signin: 'Tu sesión ha caducado. Vuelve a entrar.',
      owner: 'Solo el dueño del espacio puede gestionar el plan.',
      conflict:
        'No se pudo preparar el pago. Si ya tienes una suscripción, cambia de plan desde «Gestionar pago y facturas»; si no, inténtalo más tarde.',
      unavailable: 'La facturación no está disponible ahora mismo. Inténtalo más tarde.',
    },
    signIn: 'Entrar de nuevo',
    returned: {
      success: 'Pago recibido. El plan se actualiza en unos segundos.',
      cancelled: 'Pago cancelado. No se ha cobrado nada.',
    },
    plan: {
      eyebrow: 'Plan actual',
      noPlan: 'Sin plan',
      perMonth: '{price} al mes',
      taxIncluded: '{tax} incluido',
      taxName: 'IVA',
      change: 'Cambiar plan',
      portal: 'Gestionar pago y facturas',
      portalNote: '«Gestionar pago y facturas» abre el portal de pagos de Stripe en otra pestaña.',
    },
    status: {
      label: {
        none: 'Sin plan',
        trial: 'Prueba',
        trial_ended: 'Prueba terminada',
        courtesy: 'Cortesía',
        courtesy_ended: 'Cortesía terminada',
        active: 'Activo',
        trialing: 'Prueba',
        past_due: 'Pago pendiente',
        canceled: 'Cancelado',
        unknown: 'Estado sin identificar',
      },
      daysLeft: { one: 'queda {n} día', other: 'quedan {n} días' },
      endsToday: 'termina hoy',
      explain: {
        none: 'Este espacio todavía no tiene plan. Elige uno para empezar.',
        trial:
          'Durante la prueba no se cobra nada. Elige un plan antes de que termine para mantener el acceso de edición.',
        trial_ended: 'La prueba ha terminado. Elige un plan para recuperar el acceso de edición.',
        courtesy:
          'Tienes este plan de cortesía: no se cobra nada hasta que termine. Elige un plan antes para mantener el acceso de edición.',
        courtesy_ended:
          'La cortesía ha terminado. Elige un plan para recuperar el acceso de edición.',
        active: 'Tu suscripción está al día.',
        trialing:
          'Durante la prueba no se cobra nada. Elige un plan antes de que termine para mantener el acceso de edición.',
        past_due:
          'No se pudo cobrar el último pago. Actualiza tu método de pago en «Gestionar pago y facturas».',
        canceled: 'La suscripción está cancelada. Elige un plan para volver a editar.',
        unknown: 'Para ver el detalle de tu suscripción, abre «Gestionar pago y facturas».',
      },
    },
    usage: {
      title: 'Uso del plan',
      editors: 'Editores',
      projects: 'Proyectos activos',
      storage: 'Almacenamiento',
      of: '{used} de {limit}',
      unlimited: '{used} · sin límite',
    },
    credits: {
      title: 'Créditos de IA',
      balance: 'Saldo',
      amount: { one: '{n} crédito', other: '{n} créditos' },
      used: 'Usados este mes (créditos)',
      cap: 'Tope mensual',
      noCap: 'Sin tope',
      capUse: 'Uso del tope',
      buy: 'Comprar créditos',
      noteBefore: 'El tope y quién aprueba el gasto se ajustan en',
      noteLink: 'Ajustes › Gasto',
      warning: 'Te acercas al tope mensual de créditos.',
      paused: 'La IA está en pausa: {reason}',
      pausedReason: {
        no_credits: 'no queda saldo. Compra créditos o espera al siguiente mes.',
        cap_reached:
          'has llegado al tope mensual. Súbelo en Ajustes › Gasto o espera al siguiente mes.',
        other: 'revisa el saldo y el tope.',
      },
    },
    changeDialog: {
      title: 'Cambiar plan',
      body: 'Elige un plan. El pago se hace en Stripe y vuelves aquí.',
      interval: 'Periodo de pago',
      month: 'Mensual',
      year: 'Anual',
      perMonth: '{price} al mes',
      perYear: '{price} al año',
      taxIncluded: 'Precios con {tax} incluido.',
      taxFinal: 'El impuesto final se calcula según tu país al pagar.',
      taxExcluded: 'Precios sin impuestos.',
      current: 'Plan actual',
      choose: 'Elegir',
      unavailable: 'No disponible',
      empty: 'No hay planes disponibles ahora mismo.',
      seats: { one: '{n} editor', other: '{n} editores' },
      projects: { one: '{n} proyecto activo', other: '{n} proyectos activos' },
      working: 'Abriendo el pago…',
      subscribed:
        'Ya tienes una suscripción. Para cambiar de plan usa «Gestionar pago y facturas».',
    },
    creditsDialog: {
      title: 'Comprar créditos',
      body: 'Elige un paquete. El pago se hace en Stripe y vuelves aquí.',
      taxIncluded: 'Precios con {tax} incluido.',
      taxFinal: 'El impuesto final se calcula según tu país al pagar.',
      taxExcluded: 'Precios sin impuestos.',
      expires: { one: 'Caducan a los {n} mes', other: 'Caducan a los {n} meses' },
      buy: 'Comprar',
      empty: 'No hay paquetes disponibles ahora mismo.',
      working: 'Abriendo el pago…',
    },
  },
};
