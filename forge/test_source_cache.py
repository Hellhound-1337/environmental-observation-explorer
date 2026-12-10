import base64
from contextlib import contextmanager
from datetime import datetime,timezone
import hashlib
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import app
import source_cache as c
import station_data as d


@contextmanager
def listener(cache,offline=False):
    with app.Server(0,cache) as server:
        server.offline_mode=offline
        worker=threading.Thread(target=server.serve_forever,daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join(timeout=3)


def request(server,path,data=None):
    port=server.server_port
    c=http.client.HTTPConnection("127.0.0.1",port,timeout=5)
    try:
        c.request("GET" if data is None else "POST",path,
                  None if data is None else json.dumps(data),
                  {"Origin":f"http://127.0.0.1:{port}","Content-Type":"application/json"})
        result=c.getresponse()
        return result.status,json.loads(result.read())
    finally:
        c.close()


class SourceManager(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.cache=c.Cache(self.root)
        self.baseline,self.raw,self.receipt=d.offline_snapshot()
        self.request={"stations":self.receipt["stations"],"start":self.receipt["start"],"end":self.receipt["end"]}

    def test_genuine_sealed_raw_snapshot_freeze_restart_exact_replay(self):
        with listener(self.cache,True) as server:
            self.assertEqual(request(server,"/freeze",{})[0],200)
            info=request(server,"/sources")[1]
            self.assertFalse(info["freeze_allowed"])
            self.assertFalse(info["slots"]["last"]["available"])
            self.assertEqual(info["slots"]["frozen"]["raw_sha256"],d.DEFAULT_SHA)
            self.assertEqual(request(server,"/refresh",self.request)[0],400)
        with listener(self.cache,True) as server:
            status,data=request(server,"/replay",{"slot":"frozen"})
            self.assertEqual(status,200)
            self.assertEqual(data["provenance"]["transport"],"local frozen NOAA replay")
            self.assertEqual(data["records"],self.baseline["records"])
            self.assertEqual(data["provenance"]["retrieved_utc"],self.receipt["retrieved_utc"])
            self.assertEqual(hashlib.sha256(self.cache.read("frozen")[1]).hexdigest(),d.DEFAULT_SHA)
            self.assertEqual(request(server,"/compare",{**self.request,"layer":"PRCP"})[1]["paired"]["mean_second_minus_first"],"3.025")

    def test_validated_refresh_transaction_and_denial_status_test_transport(self):
        with listener(self.cache) as server, patch("app.d.fetch_noaa_snapshot",
            return_value=(self.baseline,self.raw,self.receipt)) as substitute:
            self.assertEqual(request(server,"/refresh",self.request)[0],200)
            self.assertEqual(substitute.call_count,1)
            self.assertEqual(request(server,"/sources")[1]["refresh"]["state"],"verified")
        before=self.cache.path("last").read_bytes()
        with listener(self.cache) as server, patch("app.d.fetch_noaa_snapshot",
            side_effect=ValueError("NOAA HTTP 403; no retries")) as substitute:
            data=request(server,"/dataset")[1]
            self.assertEqual(data["provenance"]["transport"],"local last-known-good NOAA replay")
            self.assertEqual(request(server,"/refresh",self.request)[0],400)
            self.assertEqual(request(server,"/refresh",self.request)[0],400)
            self.assertEqual(substitute.call_count,1)
            info=request(server,"/sources")[1]
            self.assertEqual(info["refresh"]["state"],"failed_retained")
            self.assertTrue(info["refresh_blocked"])
            self.assertEqual(request(server,"/dataset")[1],data)
        self.assertEqual(self.cache.path("last").read_bytes(),before)

    def test_invalid_checkpoint_is_not_replayed_or_replaced(self):
        self.cache.write("last",self.raw,self.receipt)
        path=self.cache.path("last")
        text=json.loads(path.read_text())
        text["raw_b64"]="YQ=="
        path.write_text(json.dumps(text))
        before=path.read_bytes()
        with listener(self.cache,True) as server:
            data=request(server,"/dataset")[1]
            self.assertEqual(data["provenance"]["transport"],"cached official archive")
            self.assertTrue(request(server,"/sources")[1]["slots"]["last"]["invalid"])
            self.assertEqual(request(server,"/replay",{"slot":"last"})[0],400)
        with self.assertRaisesRegex(ValueError,"checksum"):
            self.cache.write("last",self.raw,self.receipt)
        self.assertEqual(path.read_bytes(),before)

    def test_four_station_import_pair_counts_and_no_source_cache_leak(self):
        cols=",".join(d.CSV_FIELDS)
        entries="\n".join(["A,Local A,30,-97,2020-09-02,PRCP,0,mm,measured_zero",
                           "B,Local B,31,-97,2020-09-02,PRCP,2,mm,reported",
                           "C,Local C,32,-97,2020-09-02,PRCP,,mm,trace",
                           "D,Local D,33,-97,2020-09-02,PRCP,5,mm,reported"])
        data=base64.b64encode((cols+"\n"+entries+"\n").encode()).decode()
        with listener(self.cache,True) as server:
            self.assertEqual(request(server,"/import",{"csv":data})[0],200)
            result=request(server,"/compare",{"stations":["A","B","C","D"],"start":"2020-09-02","end":"2020-09-02","layer":"PRCP"})[1]
            self.assertEqual(len(result["pairwise"]),6)
            pairs={(r["first"],r["second"]):r for r in result["pairwise"]}
            self.assertEqual(pairs["A","D"]["mean_second_minus_first"],"5")
            self.assertEqual(pairs["C","D"]["n"],0)
            self.assertIsNone(pairs["C","D"]["mean_second_minus_first"])
            self.assertEqual(request(server,"/freeze",{})[0],400)
            self.assertEqual(list(self.root.iterdir()),[])

    def test_staleness_is_retrieval_only(self):
        day=datetime(2026,12,8,tzinfo=timezone.utc)
        self.assertEqual(c.freshness({"retrieved_utc":"2026-12-01T00:00:00Z"},day)["state"],"stale")
        self.assertEqual(c.freshness({"retrieved_utc":"2026-12-07T00:00:00Z"},day)["state"],"recent_retrieval")
        self.assertEqual(c.freshness({"retrieved_utc":"2026-12-09T00:00:00Z"},day)["state"],"timestamp_ahead")
