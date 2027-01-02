# SPDX-License-Identifier: AGPL-3.0-or-later
"""Input and output models shared by the API and the MCP server (one service layer, ADR-003)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator

from lightwake_domain.enums import (
    TAKES_MAX,
    TAKES_MIN,
    ChecklistKind,
    DeliveryTarget,
    DocumentKind,
    DroneClass,
    EdgeKind,
    FrameStylePreset,
    GearCategory,
    GearDocumentKind,
    GearStatus,
    ImageRelease,
    LocationRole,
    MaintenanceKind,
    MarkerKind,
    MixSpanKind,
    NodeKind,
    Orientation,
    PermitKind,
    PermitStatus,
    PersonRole,
    Privacy,
    ProjectKind,
    RealityStatus,
    Setting,
    ShootStatus,
    SoundCueKind,
)


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Guarded(In):
    """A write that may carry the `updated_at` the editor read. If the row changed since, the save
    is refused with a `stale` conflict (409). Absent: no check (the MCP only when it chooses to)."""

    expected_updated_at: datetime | None = Field(
        default=None,
        description="Optimistic concurrency: the `updated_at` you read. A newer row answers 409 stale.",
    )


# Keys that are about the write, not the row: never copied onto a model.
GUARD_KEYS: set[str] = {"expected_updated_at"}


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ── Projects ────────────────────────────────────────────────────────────────


#: The longest custom frame style (E101); the improver's answer fits well inside it.
FRAME_STYLE_MAX = 2000
SHOT_VOCABULARY_MAX = 16


class ProjectIn(In):
    title: str = Field(min_length=1, max_length=300)
    subtitle: str | None = None
    kind: ProjectKind = ProjectKind.VIDEO
    privacy: Privacy = Privacy.PRIVATE
    target_duration_s: Decimal | None = None
    content_end_s: Decimal | None = None
    fps: int = 25
    frame_style: str = Field(default="", max_length=FRAME_STYLE_MAX)
    #: None: the house look, or `custom` when `frame_style` has text (`frame_styles.initial_preset`)
    frame_style_preset: FrameStylePreset | None = None
    angle: str | None = None
    contrasts: list[str] = []
    language: str = "es"
    timezone: str = "Europe/Madrid"
    shoot_from: date | None = None
    shoot_to: date | None = None
    note: str | None = None


class ProjectPatch(In):
    title: str | None = None
    subtitle: str | None = None
    privacy: Privacy | None = None
    target_duration_s: Decimal | None = None
    content_end_s: Decimal | None = None
    frame_style: str | None = Field(default=None, max_length=FRAME_STYLE_MAX)
    frame_style_preset: FrameStylePreset | None = None
    angle: str | None = None
    contrasts: list[str] | None = None
    language: str | None = None
    timezone: str | None = None
    shoot_from: date | None = None
    shoot_to: date | None = None
    status: str | None = None
    current_stage: str | None = None
    note: str | None = None
    guide_theme: dict | None = None


class ProjectCover(Out):
    """The cover as URLs the API serves (`?w=` picks a rendition, ADR-028; with none made yet the
    original is served, so every URL always works)."""

    asset_id: uuid.UUID
    url: str
    w320: str
    w640: str


def cover_of(asset_id: uuid.UUID | None) -> ProjectCover | None:
    if asset_id is None:
        return None
    base = f"/v1/assets/{asset_id}"
    return ProjectCover(asset_id=asset_id, url=base, w320=f"{base}?w=320", w640=f"{base}?w=640")


class ProjectCoverIn(In):
    asset_id: uuid.UUID


class ProjectSummary(Out):
    id: uuid.UUID
    slug: str
    title: str
    subtitle: str | None
    kind: str
    privacy: str
    status: str
    archived_at: datetime | None = None
    current_stage: str
    default_narrator_id: uuid.UUID | None = None
    angle: str | None
    # Not stored: set on read by `projects.attach_list_stats` for the project list. `duration_s` is
    # the end of the last shot, else the target duration.
    shot_count: int | None = None
    duration_s: float | None = None
    cover_asset_id: uuid.UUID | None = None
    # Not in the API: the active frame of the first shot that has one, set on read by
    # `projects.attach_derived_covers` for a project with no pinned cover (no migration, nothing stored).
    derived_cover_asset_id: uuid.UUID | None = Field(default=None, exclude=True)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def cover(self) -> ProjectCover | None:
        return cover_of(self.cover_asset_id or self.derived_cover_asset_id)


# ── Structure ───────────────────────────────────────────────────────────────


class PartIn(In):
    order: int = Field(ge=1)
    name: str
    subtitle: str | None = None
    start_s: Decimal | None = None
    external_key: str | None = None


class RealityIn(In):
    status: RealityStatus = RealityStatus.TO_CHECK
    note: str | None = None
    checked_on: date | None = None


class ShotIn(Guarded):
    """Upsert key: `external_key`, else `code` ("1.1"). The code locates part and order."""

    code: str | None = Field(default=None, pattern=r"^\d+\.\d+$")
    external_key: str | None = None
    part: int | None = Field(default=None, ge=1)
    order: int | None = Field(default=None, ge=1)
    start_s: Decimal | None = None
    end_s: Decimal | None = None
    group: str | None = None
    what: str = ""
    text: str | None = None
    spoken: bool = False
    voice_block: str | None = Field(default=None, pattern=r"^V\d+$")
    site: str = ""
    camera: str = ""
    height: str = ""
    light: str = ""
    sound: str = ""
    when: str = ""
    window: dict | None = None
    reality: RealityIn | None = None
    why: str | None = None
    frame_prompt: str = ""
    shoot_status: ShootStatus | None = None
    essential: bool | None = None
    # a known value (ShotSize, Movement, Rig) or a short text; the columns keep 16 characters
    shot_size: str | None = Field(default=None, max_length=SHOT_VOCABULARY_MAX)
    movement: str | None = Field(default=None, max_length=SHOT_VOCABULARY_MAX)
    rig: str | None = Field(default=None, max_length=SHOT_VOCABULARY_MAX)
    # Photo projects only (ADR-007); ignored on video projects.
    orientation: Orientation | None = Field(
        default=None, description="Photo projects only: landscape, portrait or square."
    )
    takes_target: int | None = Field(
        default=None, ge=TAKES_MIN, le=TAKES_MAX, description="Photo projects only: takes (1-99)."
    )
    delivery_target: DeliveryTarget | None = Field(
        default=None,
        description="Photo projects only: web, print, instagram_feed, instagram_story or other.",
    )
    delivery: str | None = Field(
        default=None,
        max_length=200,
        description="Photo projects only: size or aspect of the delivery, e.g. '4:5' or '30x40 cm'.",
    )
    locations: list[str] | None = None  # location names, first is primary
    permits: list[str] | None = None  # permit entities
    is_example: bool | None = Field(
        default=None,
        description=(
            "Marks a template example shot. Honoured when the shot is created; on an existing "
            "shot only `false` counts (keep it), and a real change of the shot sets it to false."
        ),
    )
    # Read-only echo of the export (ADR-031): accepted so a shot from view_project can be sent back
    # as it is, and ignored. Gear changes go through the shot gear endpoints or `propose_gear`.
    gear: list[Any] | None = Field(
        default=None,
        description="Read-only echo of the export; ignored. Gear is assigned with propose_gear.",
    )


class LocationIn(Guarded):
    name: str
    map_query: str | None = None
    lat: Decimal | None = Field(default=None, ge=-90, le=90)
    lon: Decimal | None = Field(default=None, ge=-180, le=180)
    timezone: str = "Europe/Madrid"
    public: bool = True
    access: str | None = None
    tide_station: str | None = None
    notes: str | None = None
    external_key: str | None = None
    setting: Setting | None = Field(
        default=None, description="interior or exterior; null when nobody has said."
    )


# ── Places (the member's own reusable library) ──────────────────────────────


class PlaceIn(In):
    name: str = Field(min_length=1, max_length=300)
    setting: Setting = Setting.INTERIOR
    map_query: str | None = None
    lat: Decimal | None = Field(default=None, ge=-90, le=90)
    lon: Decimal | None = Field(default=None, ge=-180, le=180)
    timezone: str = "Europe/Madrid"
    access: str | None = None
    tide_station: str | None = None
    notes: str | None = None


class PlacePatch(Guarded):
    """What changes. Absent keeps; an explicit null clears the optional fields."""

    name: str | None = Field(default=None, min_length=1, max_length=300)
    setting: Setting | None = None
    map_query: str | None = None
    lat: Decimal | None = Field(default=None, ge=-90, le=90)
    lon: Decimal | None = Field(default=None, ge=-180, le=180)
    timezone: str | None = None
    access: str | None = None
    tide_station: str | None = None
    notes: str | None = None


class NewPlaceIn(In):
    """The quick creation of a place while picking one for a shot."""

    name: str = Field(min_length=1, max_length=300)
    setting: Setting = Setting.INTERIOR


class _SiteChoice(In):
    new: NewPlaceIn | None = None
    place_id: uuid.UUID | None = None
    role: LocationRole = LocationRole.PRIMARY
    #: with `primary`, the place that was first leaves the shot instead of becoming plan B
    replace: bool = False


class UsePlaceIn(_SiteChoice):
    """Put one of your places at a shot: exactly one of `place_id` or `new`."""


class UsePlaceOnShotsIn(_SiteChoice):
    """The same place for many shots: exactly one of `place_id`, `location_id` or `new`."""

    codes: list[str] = Field(min_length=1, max_length=500)
    #: a location the project already has
    location_id: uuid.UUID | None = None

    @field_validator("codes")
    @classmethod
    def _distinct(cls, codes: list[str]) -> list[str]:
        if len(set(codes)) != len(codes):
            raise ValueError("shot codes must be distinct")
        return codes


class ShotLink(In):
    location_id: uuid.UUID
    role: LocationRole


class ShotLinks(In):
    """The locations of one shot, in order: the first is `primary`, the rest `alternative`."""

    code: str
    links: list[ShotLink] = Field(max_length=100)

    @model_validator(mode="after")
    def _ordered(self) -> ShotLinks:
        if len({link.location_id for link in self.links}) != len(self.links):
            raise ValueError("a location appears twice in one shot")
        primary = [link.role == LocationRole.PRIMARY for link in self.links]
        if primary != [i == 0 for i in range(len(self.links))]:
            raise ValueError("the first link is primary and the rest are alternative")
        return self


class SetShotLocationsIn(In):
    """Exact links for some shots. `expected` is what the caller believes they have now; `drop` are
    locations the call being undone created, to remove if nothing else uses them."""

    items: list[ShotLinks] = Field(min_length=1, max_length=500)
    expected: list[ShotLinks] | None = Field(default=None, max_length=500)
    drop: list[uuid.UUID] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _codes(self) -> SetShotLocationsIn:
        codes = [item.code for item in self.items]
        if len(set(codes)) != len(codes):
            raise ValueError("shot codes must be distinct")
        if self.expected is not None and sorted(x.code for x in self.expected) != sorted(codes):
            raise ValueError("expected must name the same shots as items")
        return self


class PermitIn(Guarded):
    entity: str
    scope: str = ""
    kind: PermitKind = PermitKind.PLACE
    contact: str | None = None
    status: PermitStatus = PermitStatus.NOT_REQUESTED
    requested_on: date | None = None
    on_date: date | None = None
    notes: str | None = None


class PersonIn(Guarded):
    name: str
    role: PersonRole = PersonRole.CHARACTER
    planned: bool = True
    contact: str | None = None
    notes: str | None = None
    project_level: bool = True  # False: a workspace contact reusable across projects
    image_release: ImageRelease = ImageRelease.NOT_REQUESTED


# ── Preparation: by-id writes of permits, people and checklists ─────────────

PERMIT_ENTITY_MAX = 300
PERSON_NAME_MAX = 200
#: The most rows one bulk edit (or its undo) changes.
BULK_MAX = 500


def _refuse_null(model: BaseModel, *names: str) -> None:
    """In a patch an absent field is left alone; an explicit null only clears a nullable one."""
    for name in names:
        if name in model.model_fields_set and getattr(model, name) is None:
            raise ValueError(f"{name} cannot be null")


class PermitCreate(In):
    entity: str = Field(min_length=1, max_length=PERMIT_ENTITY_MAX)
    scope: str = ""
    kind: PermitKind = PermitKind.PLACE
    contact: str | None = None
    status: PermitStatus = PermitStatus.NOT_REQUESTED
    requested_on: date | None = None
    on_date: date | None = None
    notes: str | None = None
    shots: list[str] = Field(default_factory=list, description="Codes of the shots that need it.")


class PermitPatch(Guarded):
    entity: str | None = Field(default=None, min_length=1, max_length=PERMIT_ENTITY_MAX)
    scope: str | None = None
    kind: PermitKind | None = None
    contact: str | None = None
    status: PermitStatus | None = None
    requested_on: date | None = None
    on_date: date | None = None
    notes: str | None = None
    shots: list[str] | None = Field(default=None, description="Replaces the shots that need it.")

    @model_validator(mode="after")
    def _nulls(self) -> PermitPatch:
        _refuse_null(self, "entity", "scope", "kind", "status", "shots")
        return self


class PermitBulkItem(Guarded):
    id: uuid.UUID
    status: PermitStatus | None = None
    contact: str | None = None
    requested_on: date | None = None

    @model_validator(mode="after")
    def _nulls(self) -> PermitBulkItem:
        _refuse_null(self, "status")
        return self


class PermitBulkIn(In):
    items: list[PermitBulkItem] = Field(min_length=1, max_length=BULK_MAX)


class PersonPatch(Guarded):
    name: str | None = Field(default=None, min_length=1, max_length=PERSON_NAME_MAX)
    role: PersonRole | None = None
    contact: str | None = None
    notes: str | None = None
    image_release: ImageRelease | None = None
    planned: bool | None = None
    shots: list[str] | None = Field(default=None, description="Replaces the shots they are in.")

    @model_validator(mode="after")
    def _nulls(self) -> PersonPatch:
        _refuse_null(self, "name", "role", "image_release", "planned", "shots")
        return self


class PersonBulkItem(Guarded):
    id: uuid.UUID
    image_release: ImageRelease


class PersonBulkIn(In):
    items: list[PersonBulkItem] = Field(min_length=1, max_length=BULK_MAX)


class ChecklistPatch(In):
    done: bool | None = None
    text: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _nulls(self) -> ChecklistPatch:
        _refuse_null(self, "done", "text")
        return self


class ChecklistOrderIn(In):
    list: ChecklistKind
    ids: list[uuid.UUID]


class DocumentIn(Guarded):
    kind: DocumentKind
    title: str
    body_md: str = ""
    source: dict | None = None
    order: int = 0


#: Bounds of the by-id document writes (the title column is `String(300)`).
DOCUMENT_TITLE_MAX = 300
DOCUMENT_BODY_MAX = 500_000


class DocumentCreate(In):
    kind: DocumentKind = DocumentKind.NOTE
    title: str = Field(min_length=1, max_length=DOCUMENT_TITLE_MAX)
    body_md: str = Field(default="", max_length=DOCUMENT_BODY_MAX)


class DocumentPatch(Guarded):
    """Absent fields keep what the document has. The kind of a document never changes."""

    title: str | None = Field(default=None, min_length=1, max_length=DOCUMENT_TITLE_MAX)
    body_md: str | None = Field(default=None, max_length=DOCUMENT_BODY_MAX)


class ProjectNarratorIn(Guarded):
    narrator_id: uuid.UUID | None = Field(
        description="A live narrator of the workspace, or null to clear the project's default."
    )


class VoiceBlockIn(Guarded):
    code: str = Field(pattern=r"^V\d+$")
    text: str = ""
    author: str | None = None
    narrator_id: uuid.UUID | None = Field(
        default=None,
        description="A live narrator of the workspace; its name becomes `author`. null unlinks.",
    )
    note: str | None = None
    lead_s: Decimal | None = None
    duck_db: Decimal | None = None


class SoundCueIn(In):
    kind: SoundCueKind
    name: str
    start_s: Decimal
    end_s: Decimal
    target_lufs: Decimal = Decimal(-36)
    max_gain_db: Decimal = Decimal(12)
    fade_in_s: Decimal = Decimal(1)
    fade_out_s: Decimal = Decimal(1)
    anchor_shot: str | None = None
    record_real: bool = False
    note: str | None = None
    asset_id: uuid.UUID | None = None  # an uploaded audio file of the project (kind sfx)


class MarkerIn(In):
    """A moment on the timeline; `highlighted` ones appear in the guide with their long text."""

    time_s: Decimal = Field(ge=0)
    name: str
    kind: MarkerKind = MarkerKind.NOTE
    color: str = "Blue"
    note: str | None = None
    highlighted: bool = False
    long_text: str | None = None


class MixSpanIn(In):
    """A stretch with no music (`no_music`), real sound only or silence. The guide shows the
    real-sound and silence ones on its timeline."""

    kind: MixSpanKind
    start_s: Decimal = Field(ge=0)
    end_s: Decimal = Field(ge=0)
    name: str | None = None


# ── Canvas and proposals ────────────────────────────────────────────────────


TAG_MAX_LEN, TAGS_MAX = 40, 20


def normalize_tags(tags: list[str]) -> list[str]:
    """Canvas tags as stored: trimmed, inner spaces collapsed, lower case, no empties or repeats,
    in the order given (the first one decides the column of «Ordenar por etiquetas")."""
    out: list[str] = []
    for raw in tags:
        tag = " ".join(str(raw).split()).lower()
        if not tag:
            continue
        if len(tag) > TAG_MAX_LEN:
            raise ValueError(f"a tag is at most {TAG_MAX_LEN} characters")
        if tag not in out:
            out.append(tag)
    if len(out) > TAGS_MAX:
        raise ValueError(f"a node has at most {TAGS_MAX} tags")
    return out


class NodeIn(In):
    kind: NodeKind
    ref: str | None = None  # domain node: shot code, part order, location name, voice code…
    x: float | None = None  # None: a free spot is chosen
    y: float | None = None
    width: float | None = None
    height: float | None = None
    content: dict | None = None
    style: dict | None = None
    tags: list[str] = Field(default_factory=list)

    _tags = field_validator("tags")(classmethod(lambda cls, v: normalize_tags(v)))


class NodeTagsIn(In):
    """The whole tag list of one node (what undo puts back)."""

    id: uuid.UUID
    tags: list[str]

    _tags = field_validator("tags")(classmethod(lambda cls, v: normalize_tags(v)))


class EdgeIn(In):
    source: uuid.UUID
    target: uuid.UUID
    kind: EdgeKind = EdgeKind.FREE
    label: str | None = None


OpName = Literal[
    "create_part",
    "upsert_shot",
    "set_reality",
    "create_location",
    "create_permit",
    "add_note",
    "add_edge",
    "add_cue",
    "add_checklist_item",
    "update_project",
    "assign_gear",
    "update_location",
    "update_permit",
    "reorder_shots",
]


class ChangeIn(In):
    """One operation of a proposal. Applied through the same services on accept (ADR-019)."""

    op: OpName
    data: dict[str, Any] = {}
    why: str = ""
    paid: bool = False  # generations are never part of an auto-apply; they need their own OK


class ProposalIn(In):
    request: str
    summary: str = ""
    changes: list[ChangeIn] = Field(min_length=1)
    criteria: list[str] = []
    context: dict | None = None
    canvas_id: uuid.UUID | None = None


class LocationLink(In):
    location: str
    role: LocationRole = LocationRole.PRIMARY


# ── Gear catalogue (ADR-031) ────────────────────────────────────────────────


class GearItemIn(In):
    category: GearCategory
    name: str = Field(min_length=1, max_length=200)
    brand: str | None = Field(default=None, max_length=100)
    model: str | None = Field(default=None, max_length=200)
    catalog_key: str | None = Field(default=None, max_length=80)
    serial_number: str | None = Field(default=None, max_length=120)
    status: GearStatus = GearStatus.READY
    purchased_on: date | None = None
    notes: str | None = None
    specs: dict[str, Any] = {}
    drone_class: DroneClass | None = None
    weight_g: int | None = Field(default=None, gt=0)
    aircraft_registration: str | None = Field(default=None, max_length=60)
    charge_cycles: int | None = Field(default=None, ge=0)
    cycle_limit: int | None = Field(default=None, gt=0)
    firmware_version: str | None = Field(default=None, max_length=40)
    firmware_checked_on: date | None = None
    next_service_on: date | None = None
    external_key: str | None = Field(default=None, max_length=120)


class GearItemPatch(In):
    """Partial: only the fields sent change (`model_fields_set`)."""

    category: GearCategory | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)
    brand: str | None = Field(default=None, max_length=100)
    model: str | None = Field(default=None, max_length=200)
    serial_number: str | None = Field(default=None, max_length=120)
    status: GearStatus | None = None
    purchased_on: date | None = None
    notes: str | None = None
    specs: dict[str, Any] | None = None
    photo_asset_id: uuid.UUID | None = None
    drone_class: DroneClass | None = None
    weight_g: int | None = Field(default=None, gt=0)
    aircraft_registration: str | None = Field(default=None, max_length=60)
    charge_cycles: int | None = Field(default=None, ge=0)
    cycle_limit: int | None = Field(default=None, gt=0)
    firmware_version: str | None = Field(default=None, max_length=40)
    firmware_checked_on: date | None = None
    next_service_on: date | None = None


class GearFromCatalogIn(In):
    catalog_key: str
    name: str | None = Field(default=None, max_length=200)
    serial_number: str | None = Field(default=None, max_length=120)
    purchased_on: date | None = None
    quantity: int = Field(default=1, ge=1, le=50)


class GearImportLineIn(In):
    """One line of a pasted list after the preview; the owner may have corrected it."""

    raw: str = ""
    category: GearCategory
    name: str = Field(min_length=1, max_length=200)
    brand: str | None = None
    model: str | None = None
    catalog_key: str | None = None
    serial_number: str | None = None
    quantity: int = Field(default=1, ge=1, le=50)


class GearImportIn(In):
    lines: list[GearImportLineIn] = Field(min_length=1, max_length=200)


NarratorKind = Literal["human", "ai"]


class NarratorIn(In):
    """A narrator of the workspace (E110g): a person who records in the booth, or an AI voice.
    An AI narrator needs the provider voice id."""

    name: str = Field(min_length=1, max_length=200)
    kind: NarratorKind = "human"
    ai_voice_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9]{1,64}$")
    ai_model: str | None = Field(default=None, max_length=80)
    notes: str | None = Field(default=None, max_length=2000)


class NarratorPatch(In):
    """Only the fields sent change. `archived` true archives, false brings it back."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    kind: NarratorKind | None = None
    ai_voice_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9]{1,64}$")
    ai_model: str | None = Field(default=None, max_length=80)
    notes: str | None = Field(default=None, max_length=2000)
    archived: bool | None = None


class GearKitIn(In):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    item_ids: list[uuid.UUID] = []


class GearKitPatch(In):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    item_ids: list[uuid.UUID] | None = None


class GearMaintenanceIn(In):
    kind: MaintenanceKind
    done_on: date
    firmware_version: str | None = Field(default=None, max_length=40)
    next_due_on: date | None = None
    note: str | None = None


class GearDocumentIn(In):
    kind: GearDocumentKind
    holder: str | None = Field(default=None, max_length=200)
    number: str | None = Field(default=None, max_length=120)
    issuer: str | None = Field(default=None, max_length=200)
    valid_until: date | None = None
    item_id: uuid.UUID | None = None
    notes: str | None = None


class ShotGearIn(In):
    """Replaces the gear of a shot (order = list order)."""

    item_ids: list[uuid.UUID] = Field(default=[], max_length=60)


#: The most pieces one shot holds (also the bound of `ShotGearIn.item_ids`).
SHOT_GEAR_MAX = 60


class ShotsGearIn(In):
    """Pieces to add to many shots at once."""

    codes: list[str] = Field(min_length=1, max_length=500)
    item_ids: list[uuid.UUID] = Field(min_length=1, max_length=SHOT_GEAR_MAX)

    @field_validator("codes", "item_ids")
    @classmethod
    def _distinct(cls, values: list) -> list:
        if len(set(values)) != len(values):
            raise ValueError("shot codes and piece ids must be distinct")
        return values


class ShotGearLinks(In):
    code: str
    item_ids: list[uuid.UUID] = Field(max_length=SHOT_GEAR_MAX)


class ShotsGearRemoveIn(In):
    """Exactly the pieces to take off each shot: the `added` of a bulk add, to undo it."""

    items: list[ShotGearLinks] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def _codes(self) -> ShotsGearRemoveIn:
        if len({item.code for item in self.items}) != len(self.items):
            raise ValueError("shot codes must be distinct")
        return self


class GearAssignIn(In):
    """The `assign_gear` proposal operation: adds pieces (by id or by name) and/or a kit to a
    shot. Names resolve inside the workspace on accept; an unknown name fails the change."""

    code: str
    items: list[str] = []
    kit: str | None = None


class GearEnrichIn(In):
    """Ask for a spec sheet. `model_id` (an accepted model) + mode `firmware` looks up the current
    firmware of that model instead of its specs."""

    query: str = Field(min_length=2, max_length=500)
    category: GearCategory | None = None
    mode: Literal["specs", "firmware"] = "specs"
    model_id: uuid.UUID | None = None
    force: bool = False  # search with the AI even though the seed or the instance has a match


class GearModelReviewIn(In):
    """The owner's review of a proposed sheet: corrected values (`null` drops a field) and the
    explicit yes for regulatory fields that do not come from the manufacturer."""

    fields: dict[str, Any] = {}
    accept_unofficial_regulatory: bool = False
    brand: str | None = Field(default=None, max_length=100)
    model: str | None = Field(default=None, max_length=200)


class GearModelFieldIn(In):
    value: Any
    source_url: str | None = Field(default=None, max_length=1000)
    confidence: Literal["high", "medium", "low"] = "low"


class GearModelProposalIn(In):
    """A sheet researched by Claude with its own connectors (MCP): nothing is spent in the app."""

    brand: str = Field(min_length=1, max_length=100)
    model: str = Field(min_length=1, max_length=200)
    category: GearCategory
    fields: dict[str, GearModelFieldIn] = Field(min_length=1)
    query: str | None = Field(default=None, max_length=500)


# ── Project brief ───────────────────────────────────────────────────────────

BRIEF_LIST_MAX = 30
BRIEF_TEXT_MAX = 8000


class BriefConstraintsIn(In):
    """What the piece has to respect. Anything left out is simply not constrained."""

    max_duration_s: Decimal | None = Field(default=None, ge=0, le=86400)
    formats: list[str] = Field(default_factory=list, max_length=BRIEF_LIST_MAX)
    mandatory: list[str] = Field(
        default_factory=list,
        max_length=BRIEF_LIST_MAX,
        description="Things the piece must contain: a logo, a legal notice...",
    )


class BriefDeliverableIn(In):
    name: str = Field(default="", max_length=200)
    format: str = Field(default="", max_length=120, description="e.g. 'MP4 · 1080p'")
    duration_s: Decimal | None = Field(default=None, ge=0, le=86400)
    orientation: Orientation | None = None


class BriefIn(Guarded):
    """The project brief. A PATCH: only the fields sent change (`null` clears a nullable one),
    so repeating the same call leaves the same brief. Empty text means "to be written"."""

    client: str | None = Field(default=None, max_length=300)
    self_initiated: bool | None = None
    product: str | None = Field(default=None, max_length=BRIEF_TEXT_MAX)
    piece_type: str | None = Field(default=None, max_length=BRIEF_TEXT_MAX)
    due_date: date | None = None
    launch_date: date | None = None
    budget_amount: Decimal | None = Field(default=None, ge=0, lt=Decimal("1e10"))
    budget_currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")
    objective: str | None = Field(default=None, max_length=BRIEF_TEXT_MAX)
    key_points: list[str] | None = Field(default=None, max_length=BRIEF_LIST_MAX)
    audience: str | None = Field(default=None, max_length=BRIEF_TEXT_MAX)
    tone: str | None = Field(default=None, max_length=BRIEF_TEXT_MAX)
    reference_ids: list[uuid.UUID] | None = Field(
        default=None,
        max_length=BRIEF_LIST_MAX,
        description="Ids of references of the library (see the reference tools).",
    )
    constraints: BriefConstraintsIn | None = None
    deliverables: list[BriefDeliverableIn] | None = Field(default=None, max_length=BRIEF_LIST_MAX)
    raw_text: str | None = Field(
        default=None, max_length=60000, description="The brief as it arrived (pasted)."
    )
