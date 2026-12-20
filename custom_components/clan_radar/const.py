"""Constants for Clan Radar."""

from hashlib import sha256

DOMAIN = "clan_radar"
# Never change DOMAIN again: existing entities, links and history use it (migrate.py moved them here once).
NAME = "Clan Radar"
OLD_NAME = "Family Locator"  # titles saved before the new name
STORAGE_KEY = "clan_radar.members"
STORAGE_VERSION = 1
DB_DIR = "clan_radar"
FINDMY_DIR = "clan_radar_findmy"  # in .storage
DB_FILE = "points.db"

SIGNAL_MEMBER_UPDATED = "clan_radar_member_updated_{}"
SIGNAL_MEMBER_ADDED = "clan_radar_member_added"

CONF_RETENTION_DAYS = "retention_days"
CONF_MOVE_SPEED_MPH = "move_speed_mph"
CONF_CRASH_CHECK = "crash_check"
CONF_SPEEDING_MPH = "speeding_mph"
CONF_GEOCODER_URL = "geocoder_url"  # your own address lookup (#78)
CONF_GEOCODER_BACKEND = "geocoder_backend"  # what that server is (#103)
GEOCODER_BACKEND_NOMINATIM = "nominatim"
GEOCODER_BACKEND_PHOTON = "photon"
DEFAULT_GEOCODER_BACKEND = GEOCODER_BACKEND_NOMINATIM
CONF_VALHALLA_URLS = "valhalla_urls"  # your own road server (#100). Set = the public ones are never asked
HOME_ZONE = "zone.home"  # everyone's Home until they pick their own (#116)
TRAVEL_MAX_HOURS = 336  # travel mode: a saved place counts as Home for 1 hour up to 14 days
DOWN_CONFIRM_SECONDS = 120  # a road / address server has to stay unreachable this long before admins hear about it
DOWN_PROBE_SECONDS = 30  # how often its /status is checked once a request to it failed
CONF_RECORDER_URL = "owntracks_recorder_url"  # where import_owntracks reads older locations
CONF_PRIVATE_MODE = "private_mode"  # no road or address lookups at public services
CONF_PUBLIC_URL = "public_url"
CONF_ZONE_SYNC_UNENCRYPTED = "zone_sync_unencrypted"  # also update places on phones without encryption
DEFAULT_RETENTION_DAYS = 90
DEFAULT_MOVE_SPEED_MPH = 15
DEFAULT_CRASH_CHECK = True
DEFAULT_SPEEDING_MPH = 80

# Driving reports (driving.py). Fired once per speeding episode / hard brake / rapid launch.
EVENT_DRIVING = "clan_radar_driving_event"
DRIVING_MPH = 15            # moving this fast in the last few minutes = driving
STATS_EVERY_SECONDS = 600   # recompute this week's driving totals at most this often

INVITE_HOURS = 24
STOP_MINUTES = 4            # below walking speed this long -> back to battery-saver
STALE_MINUTES = 35          # no report this long while moving -> "no signal"
STAY_DAYS = 30              # how far back to look for when someone arrived
BACKFILL_SECONDS = 300      # point delivered this late -> backfilled
WATCH_DEFAULT_MINUTES = 15
RECHECK_SECONDS = 30 * 60   # parked and quiet this long -> wake the phone's Home Assistant app
APP_QUIET = 15 * 60         # OwnTracks silent this long -> the Home Assistant app fills in (if it's the backup)
APP_MOVED_M = 200           # ...and the app puts them this far from where OwnTracks last did -> switch its GPS on
APP_PING = 5 * 60           # while the backup is on: ask the app for a fresh location this often (away from home)
APP_PING_HOME = 30 * 60     # ...and this often at a saved place
ANSWER_SECONDS = 5 * 60     # no answer within this -> "No signal" (or "Phone dead" if battery <= 5%)

MODE_SIGNIFICANT = 1
MODE_MOVE = 2

STATUS_LIVE = "live"
STATUS_ONLINE = "online"
STATUS_STATIONARY = "stationary"
STATUS_NO_SIGNAL = "no_signal"
STATUS_PHONE_DEAD = "phone_dead"
STATUS_LOCATION_OFF = "location_off"
STATUS_WAITING = "waiting_for_phone"

SOURCE_OWNTRACKS = "owntracks"  # otherwise a source is a device_tracker entity id
SOURCE_FINDMY = "findmy"  # Apple Find My, signed in by the person themselves
SILENT_SECONDS = 12 * 3600  # trackers we can't wake (Google Maps): this long without news -> "No signal"

TAG_MAX = 64  # bytes. Apple refuses a notification with a longer tag, so it never arrives (#142)


def notice_tag(kind: str, mid: str) -> str:
    """The tag that lets one notification replace or clear another about the same person. An id made from a very long name
    is cut short, with a fingerprint of all of it, so two long names can't share a tag."""
    tag = f"{kind}_{mid}"
    if len(tag.encode()) <= TAG_MAX:
        return tag
    mark = sha256(mid.encode()).hexdigest()[:12]
    return f"{kind}_{mid[:TAG_MAX - len(kind) - len(mark) - 2]}_{mark}"
