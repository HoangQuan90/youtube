"""Constants for the TriTue YouTube Player integration."""

import logging
from datetime import timedelta

DOMAIN = "tritue_youtube_player"
LOGGER = logging.getLogger(__package__)

CONF_TOKEN = "token"
CONF_TARGET_ENTITY_ID = "target_entity_id"
CONF_ENTRY_ID = "entry_id"
CONF_SOURCE = "source"
CONF_TARGET = "target"
CONF_VOLUME_LEVEL = "volume_level"
CONF_MEDIA_CONTENT_TYPE = "media_content_type"
CONF_SHUFFLE = "shuffle"
CONF_SHUFFLE_PLAYLIST_DEFAULT = "shuffle_playlist_default"
SERVICE_PLAY_ON_PLAYERS = "play_on_players"
SERVICE_SKIP = "skip"
SERVICE_STOP_SESSION = "stop_session"
SERVICE_REMOVE_PLAYERS = "remove_players"
SERVICE_SET_SYNC_ADJUST = "set_sync_adjust"
SERVICE_PLAY_PLAYLIST = "play_playlist"
SERVICE_PLAY_QUEUE = "play_queue"
SERVICE_GET_STREAM = "get_stream"
SERVICE_LIST_PLAYLISTS = "list_playlists"
SERVICE_RECENT_SEARCHING_PLAYLIST = "recent_searching_playlist"
CARD_URL = "/tritue_youtube_player/tritue-youtube-player-card.js"
API_VERSION = "1"
DEFAULT_ADDON_URL = "http://b5248dd0-youtube-player:8099"
DEFAULT_UPDATE_INTERVAL = timedelta(seconds=5)
