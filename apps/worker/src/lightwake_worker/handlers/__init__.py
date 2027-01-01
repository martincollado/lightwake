# SPDX-License-Identifier: AGPL-3.0-or-later
"""Registry of job kinds. `send_email` only sends SMTP mail (never paid). Only `enrich_gear` and
`run_generation` call a paid provider, and only for a generation the owner approved in the app
(ADR-013, ADR-031, E2E-08); neither queues another job."""

from lightwake_worker.handlers.asset import download_asset
from lightwake_worker.handlers.audio import measure_audio
from lightwake_worker.handlers.cine import index_cine_note, ingest_cine_source
from lightwake_worker.handlers.derive import derive_asset
from lightwake_worker.handlers.dossier import generate_dossier
from lightwake_worker.handlers.email import send_email
from lightwake_worker.handlers.gear import enrich_gear
from lightwake_worker.handlers.gear_photo import fetch_gear_photo
from lightwake_worker.handlers.generation import download_generation
from lightwake_worker.handlers.guide import export_project_json, generate_guide
from lightwake_worker.handlers.project_files import purge_project_files
from lightwake_worker.handlers.run_generation import run_generation
from lightwake_worker.handlers.voice_take import measure_voice_take
from lightwake_worker.handlers.weather import refresh_weather
from lightwake_worker.runner import Handler

HANDLERS: dict[str, Handler] = {
    "generate_guide": generate_guide,
    "download_generation": download_generation,
    "download_asset": download_asset,
    "measure_audio": measure_audio,
    "export_project_json": export_project_json,
    "refresh_weather": refresh_weather,
    "generate_dossier": generate_dossier,
    "derive_asset": derive_asset,
    "measure_voice_take": measure_voice_take,
    "ingest_cine_source": ingest_cine_source,
    "index_cine_note": index_cine_note,
    "send_email": send_email,
    "enrich_gear": enrich_gear,
    "fetch_gear_photo": fetch_gear_photo,
    "run_generation": run_generation,
    "purge_project_files": purge_project_files,
}

#: run beside the other jobs, in their own lane, so a long batch never holds back mail or exports
GENERATION_KINDS = frozenset({"run_generation"})
