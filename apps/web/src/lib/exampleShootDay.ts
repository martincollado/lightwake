// SPDX-License-Identifier: AGPL-3.0-or-later
// The shoot day of «Marea baja» (the invented example): a copy of `fixtures/example/rodaje.json`
// (kept in step by exampleShootDay.test.ts) because the web image is built without `fixtures/`.
// The date is computed when the example is opened (today plus an offset, in the project's zone), so
// the example never ends up in the past. No clock time is stored: the day plan proposes the hours
// from the light each shot asks for and the coordinates of its place. Everything here is invented.

export interface ExampleShootDay {
  nota: string;
  dias_desde_hoy: number;
  zona: string;
  sitios: Record<string, { lat: number; lon: number; zona?: string }>;
  notas_sitio: string;
  planos: Record<string, { luz: string[]; imprescindible?: boolean }>;
}

export const EXAMPLE_SHOOT_DAY: ExampleShootDay = {
  nota: 'Un día de rodaje inventado para «Marea baja». La fecha se calcula al sembrar el ejemplo (hoy más «dias_desde_hoy», en la zona del proyecto) para que nunca quede en el pasado. Las horas no se guardan: salen de la luz que pide cada plano y de las coordenadas del sitio.',
  dias_desde_hoy: 3,
  zona: 'Europe/Madrid',
  sitios: {
    'Muelle viejo Villaverde de Mar': {
      lat: 43.55,
      lon: -6.0,
      zona: 'Europe/Madrid',
    },
    'Faro de Punta Gris': {
      lat: 43.56,
      lon: -5.98,
      zona: 'Europe/Madrid',
    },
    'Lonja Villaverde de Mar': {
      lat: 43.548,
      lon: -6.002,
      zona: 'Europe/Madrid',
    },
    'Playa del puerto Villaverde de Mar': {
      lat: 43.552,
      lon: -5.995,
      zona: 'Europe/Madrid',
    },
  },
  notas_sitio:
    'Coordenadas de ejemplo, no son de ningún sitio real y no están comprobadas (POR_COMPROBAR). Sirven para calcular la luz del ejemplo.',
  planos: {
    '1.1': {
      luz: ['hora_azul_manana'],
      imprescindible: true,
    },
    '1.2': {
      luz: ['hora_dorada_manana'],
    },
    '1.3': {
      luz: ['antes_del_sol'],
      imprescindible: true,
    },
    '2.1': {
      luz: ['dia'],
      imprescindible: true,
    },
    '2.2': {
      luz: ['dia'],
    },
  },
};

/** The forecast reaches 16 days ahead and a plan needs margin: the offset stays inside 2..16. */
const MIN_DAYS = 2;
const MAX_DAYS = 16;

/** The day in `YYYY-MM-DD`: today in the overlay's zone plus its offset. */
export function exampleShootDate(overlay: ExampleShootDay, now: Date = new Date()): string {
  if (overlay.dias_desde_hoy < MIN_DAYS || overlay.dias_desde_hoy > MAX_DAYS) {
    throw new RangeError(`dias_desde_hoy must be between ${MIN_DAYS} and ${MAX_DAYS}`);
  }
  const today = new Intl.DateTimeFormat('en-CA', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    timeZone: overlay.zona,
  }).format(now);
  const date = new Date(`${today}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + overlay.dias_desde_hoy);
  return date.toISOString().slice(0, 10);
}

/** What `applyExampleShootDay` sends: the project's range and zone, its places, its shots' windows. */
export function exampleShootRequests(overlay: ExampleShootDay, now: Date = new Date()) {
  const day = exampleShootDate(overlay, now);
  return {
    day,
    project: { timezone: overlay.zona, shoot_from: day, shoot_to: day },
    locations: Object.entries(overlay.sitios).map(([name, site]) => ({
      name,
      lat: site.lat,
      lon: site.lon,
      timezone: site.zona ?? overlay.zona,
      notes: overlay.notas_sitio,
    })),
    shots: Object.entries(overlay.planos).map(([code, plan]) => ({
      code,
      window: { dates: [day], light: plan.luz },
      essential: plan.imprescindible === true,
    })),
  };
}

/** The part of the API this needs, so a test can stand in for it. */
export type ExampleShootDayApi = {
  patchProject: (ref: string, patch: Record<string, unknown>) => Promise<unknown>;
  putLocations: (ref: string, items: Record<string, unknown>[]) => Promise<unknown>;
  putShots: (
    ref: string,
    shots: { code: string; window: Record<string, unknown>; essential: boolean }[],
  ) => Promise<unknown>;
};

/**
 * Gives a freshly imported example its shoot day. Best effort, like the vignettes: the project
 * already exists, so a failure never throws; the example just opens without a day. Returns whether
 * the day went up.
 */
export async function applyExampleShootDay(
  api: ExampleShootDayApi,
  slug: string,
  now: Date = new Date(),
): Promise<boolean> {
  try {
    const request = exampleShootRequests(EXAMPLE_SHOOT_DAY, now);
    await api.patchProject(slug, request.project);
    await api.putLocations(slug, request.locations);
    await api.putShots(slug, request.shots);
    return true;
  } catch {
    return false;
  }
}
