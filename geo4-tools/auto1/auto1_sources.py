"""Bounded read-only Geofabrik metadata discovery; never downloads PBF or executes suppliers.
Not invoked by AUTO1-A checks. Future trusted workflow adapter; no latest URL fallback.
"""
import datetime as dt
import errno
import http.client
import socket
import time
import urllib.error
import re
import urllib.request
from auto1 import completed_snapshot

EUROPE = "https://download.geofabrik.de/europe/"
ORIGIN = EUROPE + "ukraine/"
DEPENDENCY_REGIONS = ("belarus", "poland/lubelskie", "poland", "slovakia", "hungary", "romania", "moldova")

def discover(fetch, today):
    # fetch(url, method, maximum) -> (status, headers, bounded body)
    status, _, body=fetch(ORIGIN+"index.html", "GET", 2*1024*1024)
    if status != 200:raise ValueError("LISTING_HTTP")
    if len(body)>2*1024*1024:raise ValueError("LISTING_BOUND")
    names=sorted(set(re.findall(rb'ukraine-(\d{6})\.osm\.pbf',body)),reverse=True)
    if not names:raise ValueError("NO_DATED_LISTING")
    # Latest dated snapshot only: unavailable newest is failure, never silently choose older.
    stamp=names[0].decode("ascii")
    date=dt.datetime.strptime(stamp,"%y%m%d").date()
    url=ORIGIN+"ukraine-"+stamp+".osm.pbf"
    code, headers, _=fetch(url,"HEAD",0)
    md5code, _, raw=fetch(url+".md5","GET",4096)
    if md5code!=200 or len(raw)>4096:raise ValueError("SOURCE_MD5_BOUND")
    md5=raw.decode("ascii").split()[0]
    if not re.fullmatch("[a-f0-9]{32}",md5):raise ValueError("SOURCE_MD5_FORMAT")
    if headers.get("content-encoding", "identity") not in ("identity", ""):raise ValueError("SOURCE_ENCODING")
    entry=dict(date=date.isoformat(),url=url,completed=date<today,http_status=code,
               bytes=int(headers.get("content-length","-1")),coverage="ukraine",md5=md5,
               etag=headers.get("etag"),last_modified=headers.get("last-modified"))
    return completed_snapshot([entry],today)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("SOURCE_REDIRECT_REQUIRES_REVIEW")


def open_source(url, method, timeout, prefix=False, *, offset=0):
    allowed = url == ORIGIN + "index.html" or any(
        re.fullmatch(re.escape(f"{EUROPE}{region}/{region.rsplit('/', 1)[-1]}-") + r"[0-9]{6}\.osm\.pbf(?:\.md5)?", url)
        for region in ("ukraine", *DEPENDENCY_REGIONS)
    )
    if not allowed:
        raise ValueError("SOURCE_ORIGIN")
    headers = {"User-Agent": "TaxiHelper-GEO4-AUTO1", "Accept-Encoding": "identity"}
    if prefix:
        headers["Range"] = "bytes=0-4095"
    if offset:
        if prefix or method != "GET" or not url.endswith(".osm.pbf") or type(offset) is not int or offset < 1:
            raise ValueError("SOURCE_RANGE")
        headers["Range"] = f"bytes={offset}-"
    request = urllib.request.Request(url, method=method, headers=headers)
    return urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout)


def transient(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in {408, 429, 500, 502, 503, 504}
    if isinstance(exc, urllib.error.URLError):
        return transient(exc.reason)
    if isinstance(exc, socket.gaierror):
        return exc.errno == socket.EAI_AGAIN
    return isinstance(exc, (TimeoutError, ConnectionError, http.client.IncompleteRead)) or (
        isinstance(exc, OSError) and exc.errno in {errno.ENETUNREACH, errno.EHOSTUNREACH}
    )


def retry(operation, label, delays=(30, 120, 300)):
    for attempt, delay in enumerate((*delays, None), 1):
        try:
            return operation()
        except Exception as exc:
            if delay is None or not transient(exc):
                raise
            print(f"{label}: temporary {type(exc).__name__}, attempt {attempt}, retry in {delay}s", flush=True)
            time.sleep(delay)


def network_fetch(url, method, maximum):
    return retry(lambda: read_metadata(url, method, maximum), "Geofabrik metadata", delays=(10, 30, 60))


def read_metadata(url, method, maximum):
    with open_source(url, method, 30) as response:
        body=b"" if method=="HEAD" else response.read(maximum+1)
        if len(body)>maximum:raise ValueError("SOURCE_METADATA_BOUND")
        return response.status,{k.lower():v for k,v in response.headers.items()},body

if __name__=="__main__":
    import json
    print(json.dumps(discover(network_fetch,dt.datetime.now(dt.timezone.utc).date()),sort_keys=True))
