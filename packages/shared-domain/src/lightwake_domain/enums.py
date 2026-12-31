# SPDX-License-Identifier: AGPL-3.0-or-later
"""Closed vocabularies of the domain. Labels live in the i18n catalogs, never here."""

from enum import StrEnum


class Role(StrEnum):
    OWNER = "owner"
    EDITOR = "editor"
    VIEWER = "viewer"
    CLIENT = "client"


class ProjectKind(StrEnum):
    VIDEO = "video"
    PHOTO = "photo"


class Privacy(StrEnum):
    PUBLIC = "public"
    PRIVATE = "private"


class ProjectStatus(StrEnum):
    IDEA = "idea"
    PREPARATION = "preparation"
    SHOOTING = "shooting"
    EDITING = "editing"
    DONE = "done"
    ARCHIVED = "archived"


class Stage(StrEnum):
    """Stages of the guided chain (spec §6.2)."""

    VISION = "vision"
    STYLE = "style"
    TEXTS = "texts"
    PARTS = "parts"
    SHOTS = "shots"
    REALITY = "reality"
    FRAMES = "frames"
    SOUND = "sound"
    ANIMATIC = "animatic"
    GUIDE = "guide"
    SHOOT = "shoot"


class DocumentKind(StrEnum):
    VISION = "vision"
    VISUAL_BIBLE = "visual_bible"
    CANDIDATE_TEXTS = "candidate_texts"
    VOICE_SCRIPT = "voice_script"
    RHYTHM_MAP = "rhythm_map"
    SOURCE = "source"
    NOTE = "note"
    VOICE_DIRECTION = "voice_direction"


class RealityStatus(StrEnum):
    SAFE = "safe"
    PERMIT = "permit"
    TO_CHECK = "to_check"
    CHANGED = "changed"


# Worst-first order, used to summarise a location from its shots (spec §11, design findings).
REALITY_SEVERITY = {
    RealityStatus.TO_CHECK: 3,
    RealityStatus.CHANGED: 2,
    RealityStatus.PERMIT: 1,
    RealityStatus.SAFE: 0,
}


class ShootStatus(StrEnum):
    PENDING = "pending"
    SHOT = "shot"
    DISCARDED = "discarded"


class FrameStylePreset(StrEnum):
    """How a project's frames look (E101). The prompt text of each lives in `frame_styles`."""

    CINEMATIC = "cinematic"
    WIREFRAME = "wireframe"
    COMIC = "comic"
    CHARCOAL = "charcoal"
    WATERCOLOR = "watercolor"
    CUSTOM = "custom"


class Orientation(StrEnum):
    LANDSCAPE = "landscape"
    PORTRAIT = "portrait"
    SQUARE = "square"


class DeliveryTarget(StrEnum):
    """Where a photo is going (photo projects only, ADR-007). The size or aspect lives in the
    shot's free `delivery` text (\"4:5\", \"30x40 cm\")."""

    WEB = "web"
    PRINT = "print"
    INSTAGRAM_FEED = "instagram_feed"
    INSTAGRAM_STORY = "instagram_story"
    OTHER = "other"


# Photo-only shot fields (ADR-007): written on photo projects, ignored on video ones.
PHOTO_SHOT_FIELDS = ("orientation", "takes_target", "delivery_target", "delivery")
TAKES_MIN, TAKES_MAX = 1, 99


class ShotSize(StrEnum):
    EXTREME_WIDE = "extreme_wide"
    WIDE = "wide"
    FULL = "full"
    MEDIUM = "medium"
    CLOSE_UP = "close_up"
    DETAIL = "detail"


class Movement(StrEnum):
    STATIC = "static"
    PAN = "pan"
    TILT = "tilt"
    TRACKING = "tracking"
    ORBIT = "orbit"
    TOP_DOWN = "top_down"
    HANDHELD = "handheld"


class Rig(StrEnum):
    HANDHELD = "handheld"
    TRIPOD = "tripod"
    GIMBAL = "gimbal"
    DRONE = "drone"
    CAR = "car"
    ACTION_CAM = "action_cam"


class Setting(StrEnum):
    """Whether a place is indoors or out. On a location, NULL means nobody said."""

    INTERIOR = "interior"
    EXTERIOR = "exterior"


class LocationRole(StrEnum):
    PRIMARY = "primary"
    ALTERNATIVE = "alternative"


class PermitKind(StrEnum):
    PLACE = "place"
    DRONE = "drone"
    IMAGE_RIGHTS = "image_rights"
    OTHER = "other"


class PermitStatus(StrEnum):
    NOT_REQUESTED = "not_requested"
    REQUESTED = "requested"
    GRANTED = "granted"
    DENIED = "denied"
    NOT_NEEDED = "not_needed"


class ImageRelease(StrEnum):
    """Whether a person gave their image release. «Signed» is the label of `granted`."""

    NOT_REQUESTED = "not_requested"
    REQUESTED = "requested"
    GRANTED = "granted"
    DENIED = "denied"
    NOT_NEEDED = "not_needed"


class PersonRole(StrEnum):
    CHARACTER = "character"
    CONTACT = "contact"
    GUIDE = "guide"
    CREW = "crew"
    CLIENT = "client"


class AssetKind(StrEnum):
    FRAME = "frame"
    VOICE = "voice"
    MUSIC = "music"
    SFX = "sfx"
    SCOUTING_PHOTO = "scouting_photo"
    STOCK = "stock"
    LUT = "lut"
    REFERENCE = "reference"
    FILE = "file"
    MIX = "mix"
    GUIDE = "guide"
    GUIDE_MIX = "guide_mix"  # the reference mix rendered for the guide (a cache, not user media)
    RESOLVE_PACKAGE = "resolve_package"
    RUSH_STILL = "rush_still"
    GEAR_PHOTO = "gear_photo"


class Storage(StrEnum):
    OBJECT = "object"
    LOCAL_PATH = "local_path"
    EXTERNAL = "external"  # a hotlinked URL kept as a link, never copied (ADR-026)


class AssetOrigin(StrEnum):
    GENERATED = "generated"
    UPLOADED = "uploaded"
    LOCAL = "local"
    DERIVED = "derived"  # a web/guide rendition made by the worker from an original (ADR-028)


class SoundCueKind(StrEnum):
    EFFECT = "effect"
    AMBIENCE = "ambience"
    ROOM_TONE = "room_tone"


class MixSpanKind(StrEnum):
    NO_MUSIC = "no_music"
    REAL_SOUND_ONLY = "real_sound_only"
    SILENCE = "silence"


class MarkerKind(StrEnum):
    PART = "part"
    MOMENT = "moment"
    TITLE = "title"
    NOTE = "note"


class ChecklistKind(StrEnum):
    BEFORE_LEAVING = "before_leaving"
    SOUNDS = "sounds"
    PERMITS = "permits"


class GenerationKind(StrEnum):
    IMAGE = "image"
    VOICE = "voice"
    MUSIC = "music"
    SFX = "sfx"
    GEAR_SPECS = "gear_specs"  # ADR-031 §6 bis: a web-search spec sheet, no asset


class GenerationStatus(StrEnum):
    BUDGETED = "budgeted"
    APPROVED = "approved"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    DISCARDED = "discarded"


class NodeKind(StrEnum):
    # domain nodes (reference a row)
    SHOT = "shot"
    PART = "part"
    LOCATION = "location"
    VOICE_BLOCK = "voice_block"
    DOCUMENT = "document"
    PERMIT = "permit"
    # free nodes
    NOTE = "note"
    IMAGE = "image"
    FILE = "file"
    LINK = "link"
    SKETCH = "sketch"
    GROUP = "group"
    HEADING = "heading"
    # live views
    VIEW = "view"


DOMAIN_NODE_KINDS = frozenset(
    {
        NodeKind.SHOT,
        NodeKind.PART,
        NodeKind.LOCATION,
        NodeKind.VOICE_BLOCK,
        NodeKind.DOCUMENT,
        NodeKind.PERMIT,
    }
)


class ViewKind(StrEnum):
    STORYBOARD = "storyboard"
    MAP = "map"
    TIMELINE = "timeline"
    SHOOT_BOARD = "shoot_board"
    TABLE = "table"
    CALL_SHEET = "call_sheet"
    BRIEF = "brief"
    COMPARE_LOCATIONS = "compare_locations"
    CLIENT_SELECTS = "client_selects"


class EdgeKind(StrEnum):
    FREE = "free"
    SEQUENCE = "sequence"
    INSPIRES = "inspires"
    ALTERNATIVE = "alternative"
    REFERENCE = "reference"


class NodeOrigin(StrEnum):
    MANUAL = "manual"
    AI = "ai"
    MCP = "mcp"


class ProposalStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    PARTIAL = "partial"
    DISCARDED = "discarded"


class JobStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class ExportKind(StrEnum):
    GUIDE_HTML = "guide_html"
    RESOLVE_PACKAGE = "resolve_package"
    PROJECT_JSON = "project_json"
    DOSSIER_PDF = "dossier_pdf"
    CONFORM_PACKAGE = "conform_package"


class VoiceTakeSource(StrEnum):
    GENERATED = "generated"
    UPLOADED = "uploaded"
    RECORDED = "recorded"


class VoicePlacement(StrEnum):
    MEASURED = "measured"  # goes where it was said (needs `slot_offset_s`)
    RULE = "rule"  # the thirds rule (README §9.2 step 3)


class CueMarkKind(StrEnum):
    PAUSE = "pause"
    LONG_PAUSE = "long_pause"
    BREATH = "breath"


# ── Gear catalogue (ADR-031) ────────────────────────────────────────────────


class GearCategory(StrEnum):
    CAMERA = "camera"
    LENS = "lens"
    DRONE = "drone"
    BATTERY = "battery"
    CARD = "card"
    MICROPHONE = "microphone"
    RECORDER = "recorder"
    TRIPOD = "tripod"
    GIMBAL = "gimbal"
    LIGHT = "light"
    FILTER = "filter"
    ACCESSORY = "accessory"


class GearStatus(StrEnum):
    READY = "ready"
    NEEDS_ATTENTION = "needs_attention"
    IN_REPAIR = "in_repair"
    LOST = "lost"
    RETIRED = "retired"


class DroneClass(StrEnum):
    """EASA class marking (Reg. (UE) 2019/945). LEGACY = sold without one."""

    C0 = "C0"
    C1 = "C1"
    C2 = "C2"
    C3 = "C3"
    C4 = "C4"
    C5 = "C5"
    C6 = "C6"
    LEGACY = "legacy"


class MaintenanceKind(StrEnum):
    FIRMWARE = "firmware"
    SERVICE = "service"
    REPAIR = "repair"
    CLEANING = "cleaning"
    CALIBRATION = "calibration"
    CHECK = "check"
    OTHER = "other"


class GearDocumentKind(StrEnum):
    OPERATOR_REGISTRATION = "operator_registration"
    PILOT_A1_A3 = "pilot_a1_a3"
    PILOT_A2 = "pilot_a2"
    INSURANCE = "insurance"
    OTHER = "other"


class NotificationKind(StrEnum):
    """What a notification is about (DESIGN.md §6g). `approval_result` is what the person who asked
    gets back when the owner approves or rejects."""

    MENTION = "mention"
    REPLY = "reply"
    APPROVAL_REQUEST = "approval_request"
    APPROVAL_RESULT = "approval_result"
    ACCESS_GRANTED = "access_granted"
    PROPOSAL_ACCEPTED = "proposal_accepted"
    #: written by the instance's operator, not by a member (`notifications.broadcast`): a notice
    #: to everybody (or one workspace, or one person), and staff's answer to a support ticket
    ANNOUNCEMENT = "announcement"
    SUPPORT_REPLY = "support_reply"


class ThreadStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    ARCHIVED = "archived"
