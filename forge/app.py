"""Run the private environmental station workspace on one loopback port."""
import argparse
import base64
import csv
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import station_data as d
import source_cache as c
import reference_distribution as history
from regional_context import overlay

CSP="default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; form-action 'none'; frame-ancestors 'none'; base-uri 'none'"
ASSETS={"/":("index.html","text/html"),"/ui.css":("ui.css","text/css"),"/ui.js":("ui.js","text/javascript")}
MAX_POST=360_000


class Server(HTTPServer):
    allow_reuse_address=False

    def get_request(self):
        socket,addr=super().get_request()
        socket.settimeout(4)
        return socket,addr

    def __init__(self,port,cache=None):
        self.snapshot,raw,receipt=d.offline_snapshot()
        self.active_source=(raw,receipt)
        self.cache=cache
        self.refresh_details={"state":"not_attempted","attempt_utc":None}
        self.startup_note=None
        if cache is not None:
            try:
                hit=cache.read("last")
                if hit is not None:
                    self.snapshot,raw,receipt=hit
                    self.active_source=(raw,receipt)
            except (ValueError,OSError,KeyError,TypeError,RecursionError):
                self.startup_note="Last-known-good cache unavailable or invalid; sealed archive used."
        self.refresh_at=-float("inf")
        self.refresh_blocked=False
        self.offline_mode=False
        super().__init__(("127.0.0.1",port),Handler)

    def sources(self):
        slots={}
        for slot in c.SLOTS:
            if self.cache is None:
                slots[slot]={"available":False}
                continue
            try:
                slots[slot]=self.cache.summary(slot)
            except (OSError,ValueError,KeyError,TypeError,RecursionError):
                slots[slot]={"available":False,"invalid":True}
        return {"persistent":self.cache is not None,"startup_note":self.startup_note,
                "offline":self.offline_mode,"refresh_blocked":self.refresh_blocked,
                "refresh":self.refresh_details,"freshness":c.freshness(self.snapshot["provenance"]),
                "freeze_allowed":self.cache is not None and self.active_source is not None and not slots["frozen"].get("available") and not slots["frozen"].get("invalid"),
                "slots":slots}


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass

    @property
    def host(self):return f"127.0.0.1:{self.server.server_port}"

    def reply(self,data,status=200,content="application/json"):
        raw=data if isinstance(data,bytes) else json.dumps(data,allow_nan=False).encode()
        self.send_response(status)
        for k,v in (("Content-Type",content+"; charset=utf-8"),("Content-Length",str(len(raw))),("Content-Security-Policy",CSP),
                    ("Cache-Control","no-store"),("Referrer-Policy","no-referrer"),("X-Content-Type-Options","nosniff")):
            self.send_header(k,v)
        self.end_headers()
        self.wfile.write(raw)

    def permitted(self,mutation=False):
        return self.headers.get_all("Host",[])==[self.host] and (
            not mutation or self.headers.get_all("Origin",[])==["http://"+self.host])

    def do_GET(self):
        if not self.permitted():return self.reply(dict(error="Use the exact printed loopback address"),403)
        if self.path=="/dataset":return self.reply(self.server.snapshot)
        if self.path=="/sources":return self.reply(self.server.sources())
        if self.path not in ASSETS:return self.reply(dict(error="Not found"),404)
        name,kind=ASSETS[self.path]
        self.reply((HERE/name).read_bytes(),content=kind)

    def request_json(self):
        lengths=self.headers.get_all("Content-Length",[])
        if (len(lengths)!=1 or not lengths[0].isascii() or not lengths[0].isdigit() or
            self.headers.get("Transfer-Encoding") or self.headers.get("Content-Type")!="application/json"):
            raise ValueError("A bounded application/json request is required")
        n=int(lengths[0])
        if not 1<=n<=MAX_POST:raise ValueError("Local request exceeds size limit")
        raw=self.rfile.read(n)
        if len(raw)!=n:raise ValueError("Incomplete request")
        body=json.loads(raw,object_pairs_hook=d.strict_object)
        if not isinstance(body,dict):raise ValueError("Expected one JSON request object")
        return body

    def do_POST(self):
        if not self.permitted(True):return self.reply(dict(error="Unexpected loopback Host or Origin"),403)
        if self.path not in {"/compare","/import","/reload","/refresh","/freeze","/replay"}:return self.reply(dict(error="Not found"),404)
        try:
            body=self.request_json()
            if self.path=="/compare":
                required={"stations","start","end","layer"}
                if not required<=body.keys()<=required|{"reference","context"}:
                    raise ValueError("Choose the supplied comparison fields.")
                result=d.compare(self.server.snapshot,body["stations"],body["start"],body["end"],body["layer"])
                if "reference" in body:
                    result["historical_reference"]=history.apply(self.server.snapshot,result,body["reference"])
                if "context" in body:
                    result["regional_context"]=overlay(body["context"],result["station_points"])
                return self.reply(result)
            active_source=None
            if self.path=="/freeze":
                if body!={} or self.server.cache is None or self.server.active_source is None:
                    raise ValueError("Only an active verified NOAA snapshot can be frozen into an enabled cache.")
                self.server.cache.write("frozen",*self.server.active_source)
                return self.reply(self.server.snapshot)
            if self.path=="/replay":
                if set(body)!={"slot"} or self.server.cache is None or type(body["slot"]) is not str:
                    raise ValueError("Replay requires an enabled local cache and a named slot.")
                hit=self.server.cache.read(body["slot"])
                if hit is None:raise ValueError("The selected local checkpoint is unavailable.")
                next_data,raw,receipt=hit
                active_source=(raw,receipt)
            elif self.path=="/import":
                if set(body)!={"csv"} or not isinstance(body["csv"],str):
                    raise ValueError("Supply one authorized local CSV")
                next_data=d.load_user_csv(base64.b64decode(body["csv"],validate=True))
            elif self.path=="/reload":
                if body!={}:raise ValueError("Unknown restore options.")
                next_data,raw,receipt=d.offline_snapshot()
                active_source=(raw,receipt)
            else:
                d.noaa_query(body["stations"],body["start"],body["end"])
                if self.server.offline_mode:raise ValueError("This session was started in offline mode.")
                if self.server.refresh_blocked:
                    raise ValueError("Refresh suspended after NOAA denied access; no repeat attempts in this session.")
                now=time.monotonic()
                if now-self.server.refresh_at<30:raise ValueError("Wait at least 30 seconds before another attended refresh.")
                self.server.refresh_at=now
                asked=datetime.now(timezone.utc).isoformat()
                try:
                    next_data,raw,receipt=d.fetch_noaa_snapshot(body["stations"],body["start"],body["end"])
                    if self.server.cache is not None:
                        self.server.cache.write("last",raw,receipt)
                except (ValueError,OSError,KeyError,TypeError,RecursionError) as e:
                    if str(e).startswith(("NOAA HTTP 401","NOAA HTTP 403")):self.server.refresh_blocked=True
                    self.server.refresh_details={"state":"failed_retained","attempt_utc":asked,"message":str(e)[:180]}
                    raise ValueError("NOAA update or cache validation failed; last-known-good observations retained. "+str(e)[:120]) from None
                self.server.refresh_details={"state":"verified","attempt_utc":asked}
                active_source=(raw,receipt)
            self.server.snapshot=next_data
            self.server.active_source=active_source
        except (ValueError,KeyError,TypeError,OverflowError,OSError,csv.Error,RecursionError) as e:
            return self.reply(dict(error=str(e)[:270],state="Current snapshot unchanged"),400)
        self.reply(self.server.snapshot)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port",type=int,default=0)
    p.add_argument("--offline",action="store_true",help="Do not expose the user-triggered provider call")
    p.add_argument("--cache-dir",type=Path,help="Opt into a local validated NOAA cache in an existing private directory")
    a=p.parse_args()
    if not 0<=a.port<=65535:p.error("port must be 0–65535")
    try:
        cache=c.Cache(a.cache_dir) if a.cache_dir else None
        with Server(a.port,cache) as server:
            if a.offline:server.offline_mode=True
            print(f"http://127.0.0.1:{server.server_port}/",flush=True)
            try:server.serve_forever()
            except KeyboardInterrupt:pass
    except (OSError,ValueError) as e:p.error(str(e))


if __name__=="__main__":main()
