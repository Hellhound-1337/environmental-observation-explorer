import csv
import io
import json
import unittest
from pathlib import Path
from urllib.error import HTTPError
import station_data as d


def import_csv(rows):
    out=io.StringIO()
    w=csv.writer(out)
    w.writerow(d.CSV_FIELDS);w.writerows(rows)
    return d.load_user_csv(out.getvalue().encode())


class Contract(unittest.TestCase):
    def test_actual_archive_two_stations_and_metric(self):
        z=d.offline()
        self.assertEqual(len(z["records"]),84)
        self.assertEqual({x["id"] for x in z["stations"]},set(d.STATIONS))
        b=d.compare(z,list(d.STATIONS),"2024-01-01","2024-01-14","PRCP")
        self.assertEqual(b["paired"]["n"],12)
        self.assertEqual(b["paired"]["mean_second_minus_first"],"3.025")
        self.assertEqual(b["status_counts"][d.STATIONS[0]]["trace"],2)
        self.assertEqual(b["status_counts"][d.STATIONS[1]]["trace"],1)
        self.assertEqual(b["status_counts"][d.STATIONS[0]]["measured_zero"],5)
        self.assertEqual({x["unit"] for x in b["rows"]},{"mm"})
        c=d.compare(z,list(d.STATIONS),"2024-01-01","2024-01-14","TMAX")
        self.assertEqual(c["paired"]["n"],14)
        self.assertEqual({x["unit"] for x in c["rows"]},{"°C"})

    def test_trace_missing_outside_distinguish_and_no_point_for_unknown(self):
        r=import_csv([("A","Local north","","","2020-08-10","PRCP","","mm","trace"),
                      ("A","Local north","","","2020-08-11","PRCP","0","mm","measured_zero"),
                      ("B","Local south","31","-97","2020-08-10","PRCP","9.5","mm","reported"),
                      ("B","Local south","31","-97","2020-08-11","PRCP","7.5","mm","reported"),
                      ("A","Local north","","","2020-08-12","TMAX","40","°C","reported")])
        b=d.compare(r,["A","B"],"2020-08-09","2020-08-13","PRCP")
        a=[x["status"] for x in b["rows"] if x["station_id"]=="A"]
        self.assertEqual(a,["outside_snapshot","trace","measured_zero","missing","outside_snapshot"])
        self.assertEqual(b["paired"]["n"],1)
        self.assertEqual(b["paired"]["mean_second_minus_first"],"7.5")
        self.assertIsNone(b["station_points"][0]["latitude_deg"])

    def test_csv_invalid_units_geography_or_duplicate(self):
        good=("A","Station","30","-98","2019-01-01","TMAX","31","°C","reported")
        for rows in ([good,good],[good[:7]+("°F","reported")],[good[:2]+("91","-98")+good[4:]], [good[:3]+("",)+good[4:]]):
            with self.subTest(rows=rows),self.assertRaises(ValueError):import_csv(rows)

    def test_noqa_bound_url_and_no_untrusted_hosts(self):
        with self.assertRaises(ValueError):d.noaa_query(["https://example.invalid"],"2024-01-01","2024-01-02")
        with self.assertRaises(ValueError):d.noaa_query([d.STATIONS[0]],"2024-01-01","2024-03-02")
        with self.assertRaises(ValueError):d.noaa_query([d.STATIONS[0],d.STATIONS[0]],"2024-01-01","2024-01-02")
        self.assertIn("units=metric",d.noaa_query(list(d.STATIONS),"2024-01-01","2024-01-14"))

    def test_noaa_denial_oneattempt(self):
        class Fake:
            attempts=0
            def open(self,request,timeout):
                self.attempts+=1
                raise HTTPError(request.full_url,403,"Forbidden",None,None)
        f=Fake()
        with self.assertRaisesRegex(ValueError,"HTTP 403; no retries"):
            d.fetch_noaa(list(d.STATIONS),"2024-01-01","2024-01-14",f)
        self.assertEqual(f.attempts,1)

    def test_validate_before_promoting_raw_snapshot(self):
        root=Path(__file__).resolve().parent
        receipt=json.loads((root/"noaa-dual-receipt.json").read_text())
        doc=(root/"noaa-dual.json").read_bytes()
        with self.assertRaisesRegex(ValueError,"does not match"):d.load_noaa(doc+b" ",receipt,"test")
        invalid=dict(receipt,url="https://example.invalid")
        with self.assertRaisesRegex(ValueError,"Unexpected NOAA"):d.load_noaa(doc,invalid,"test")
        self.assertEqual(len(d.offline()["records"]),84)
