"""Use the Playwright loopback catalog for MusicBrainz, without a production URL override."""
import os

from flacflow.core import intl_titles
from flacflow.core.online import http, identity
from flacflow.main import create_app

url = os.environ["FLACFLOW_LRCLIB_URL"] + "/ws/2"
identity.MUSICBRAINZ_URL = http.MUSICBRAINZ_URL = intl_titles.MUSICBRAINZ_URL = url
app = create_app()
