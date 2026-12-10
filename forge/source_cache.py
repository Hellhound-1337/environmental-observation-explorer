"""Opt-in bounded raw NOAA replay cache; operator CSV is never persisted here."""
import base64
from datetime import datetime,timezone
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import tempfile

import station_data as d

MAX_ENVELOPE=360000
SLOTS={"last":"s03-noaa-last.json","frozen":"s03-noaa-frozen.json"}
SCHEMA="s03-noaa-replay-v1"
STALE_HOURS=48
RECEIPT={"url","sha256","bytes","retrieved_utc","start","end","stations"}
EXTRA={"scheme","status","etag","last_modified"}


def timestamp(value):
    if type(value) is not str or len(value)>40:
        raise ValueError("Invalid retrieval timestamp.")
    point=datetime.fromisoformat(value[:-1]+"+00:00" if value.endswith("Z") else value)
    if point.tzinfo is None or point.utcoffset() is None:
        raise ValueError("Retrieval timestamp lacks timezone.")
    return point.astimezone(timezone.utc)


def freshness(provenance,now=None):
    recorded=provenance.get("retrieved_utc")
    if not recorded:return {"state":"not_applicable","hours":None}
    then=timestamp(recorded)
    now=now or datetime.now(timezone.utc)
    hours=(now-then).total_seconds()/3600
    if hours < -1:
        return {"state":"timestamp_ahead","hours":round(hours,2)}
    return {"state":"stale" if hours>STALE_HOURS else "recent_retrieval","hours":round(max(hours,0),2)}


def verify(raw,receipt,transport):
    if (type(receipt) is not dict or not RECEIPT<=set(receipt)<=RECEIPT|EXTRA
            or type(receipt["bytes"]) is not int or receipt.get("scheme","s03-noaa-snapshot-v1")!="s03-noaa-snapshot-v1"
            or receipt.get("status",200)!=200
            or any(receipt.get(k) is not None and (type(receipt[k]) is not str or len(receipt[k])>200)
                   for k in ("etag","last_modified"))):
        raise ValueError("Unexpected NOAA receipt schema.")
    timestamp(receipt["retrieved_utc"])
    return d.load_noaa(raw,receipt,transport)


def json_bytes(data):
    return json.dumps(data,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode()


class Cache:
    def __init__(self,directory):
        parent=Path(directory)
        if parent.is_symlink() or not parent.is_dir():
            raise ValueError("Choose an existing local cache directory; linked directories are not supported.")
        self.root=parent.resolve(strict=True)

    def path(self,slot):
        if slot not in SLOTS:raise ValueError("Unknown replay slot.")
        return self.root/SLOTS[slot]

    def read(self,slot):
        file=self.path(slot)
        try:
            fd=os.open(file,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        with os.fdopen(fd,"rb") as h:
            st=os.fstat(h.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1:
                raise ValueError("Replay cache must be a regular unlinked file.")
            content=h.read(MAX_ENVELOPE+1)
        if not 0<len(content)<=MAX_ENVELOPE:
            raise ValueError("Replay cache exceeds size limits.")
        envelope=json.loads(content,object_pairs_hook=d.strict_object)
        if (type(envelope) is not dict or set(envelope)!={"schema","raw_b64","receipt","envelope_sha256"}
                or envelope["schema"]!=SCHEMA or type(envelope["raw_b64"]) is not str):
            raise ValueError("Unexpected replay cache format.")
        identity={k:v for k,v in envelope.items() if k!="envelope_sha256"}
        if sha256(json_bytes(identity)).hexdigest()!=envelope["envelope_sha256"]:
            raise ValueError("Replay cache checksum failed.")
        raw=base64.b64decode(envelope["raw_b64"],validate=True)
        receipt=envelope["receipt"]
        mode="local frozen NOAA replay" if slot=="frozen" else "local last-known-good NOAA replay"
        return verify(raw,receipt,mode),raw,receipt

    def write(self,slot,raw,receipt):
        file=self.path(slot)
        lock=file.with_suffix(".lock")
        fd=os.open(lock,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
        try:
            st=os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1:
                raise ValueError("Cache lock must be a regular unlinked file.")
            try:
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("The selected cache slot is busy; previous snapshot retained.") from None
            self._write_locked(slot,raw,receipt,file)
        finally:
            os.close(fd)

    def _write_locked(self,slot,raw,receipt,file):
        prior=self.read(slot)  # Do not overwrite an invalid or linked existing cache.
        if slot=="frozen" and prior is not None:
            if prior[1:]==(raw,receipt):return
            raise ValueError("A frozen copy already exists; use a different approved cache directory.")
        verify(raw,receipt,"validating local NOAA cache")
        content={"schema":SCHEMA,"raw_b64":base64.b64encode(raw).decode("ascii"),"receipt":receipt}
        envelope=json_bytes({**content,"envelope_sha256":sha256(json_bytes(content)).hexdigest()})
        if len(envelope)>MAX_ENVELOPE:raise ValueError("Replay cache exceeds size limits.")
        fd,tmp=tempfile.mkstemp(prefix=".s03-validated-",dir=self.root)
        try:
            with os.fdopen(fd,"wb") as out:
                out.write(envelope)
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp,file)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)

    def summary(self,slot):
        hit=self.read(slot)
        if hit is None:return {"available":False}
        snapshot,_,receipt=hit
        return {"available":True,"raw_sha256":receipt["sha256"],"bytes":receipt["bytes"],
                "retrieved_utc":receipt["retrieved_utc"],"extent":snapshot["display_extent"],
                "freshness":freshness(snapshot["provenance"])}
