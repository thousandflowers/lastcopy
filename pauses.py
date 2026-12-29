"""How long to leave a site alone: a pause between requests, and a longer and longer one when it refuses."""
import email.utils
import http.client
import time
import urllib.error

GAP = 2                # seconds between two requests to the same site
FIRST, MOST = 300, 6 * 3600  # after a refusal: 5 minutes, then the double every time
MAX_ASKED = 86400      # a site cannot ask for more than a day
REFUSED = (429, 503)


def refusal(error):
    """None if the site did not refuse. Otherwise the seconds it asks to wait, 0 if it does not say."""
    while error and not isinstance(error, urllib.error.HTTPError):
        error = error.__cause__
    if not error or error.code not in REFUSED:
        return None
    asked = (error.headers or {}).get("Retry-After", "").strip()
    if asked.isascii() and asked.isdigit():
        return min(int(asked), MAX_ASKED)
    try:
        return min(max(0, email.utils.parsedate_to_datetime(asked).timestamp() - time.time()), MAX_ASKED)
    except (ValueError, TypeError):
        return 0


def unreachable(error):
    """True if the site is down, and not only this file."""
    return isinstance(error, (OSError, http.client.HTTPException)) and not isinstance(error, urllib.error.HTTPError)


def wait(asked, times):
    return max(asked or 0, min(FIRST * 2 ** min(times, 10), MOST))
