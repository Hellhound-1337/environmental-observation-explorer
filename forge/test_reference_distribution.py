from decimal import Decimal
import statistics
import json
import unittest

import reference_distribution as h
import station_data as d


class History(unittest.TestCase):
    def test_archive_matches_independent_raw_temperature_medians(self):
        rows=json.loads((d.HERE/"noaa-dual.json").read_bytes())
        source=d.offline()
        current=d.compare(source,list(d.STATIONS),"2024-01-08","2024-01-14","TMAX")
        report=h.apply(source,current,{"start":"2024-01-01","end":"2024-01-07"})
        self.assertEqual(report["source"]["raw_sha256"],d.DEFAULT_SHA)
        for x in report["by_station"]:
            s=x["station_id"]
            old=[float(r["TMAX"]) for r in rows if r["STATION"]==s and r["DATE"]<"2024-01-08"]
            fresh=[float(r["TMAX"]) for r in rows if r["STATION"]==s and r["DATE"]>="2024-01-08"]
            self.assertEqual(x["reference_numeric"],len(old))
            self.assertAlmostEqual(float(x["distribution"]["median_difference"]),statistics.median(fresh)-statistics.median(old))
            self.assertEqual(x["target_daily_ranks"][0]["below"],sum(v<fresh[0] for v in old))

    def test_sparse_reference_suppresses_summary_and_ranks(self):
        def samples(numbers):
            return [{"value":str(n) if n is not None else None,"status":"reported" if n is not None else "withheld",
                     "date":f"2024-01-{i:02d}"} for i,n in enumerate(numbers,1)]
        a=samples([0,1,2,3,4,5,6])
        b=samples([0,1,2,3,None,None,None])
        withheld=h.summarize(a,b)
        self.assertEqual(withheld["state"],"insufficient_numeric_coverage")
        self.assertEqual(withheld["target_status_counts"]["withheld"],3)
        self.assertIsNone(withheld["distribution"])
        self.assertEqual(withheld["target_daily_ranks"],[])
        b[4]={"value":"5","status":"reported","date":"2024-01-05"}
        ok=h.summarize(a,b)
        self.assertEqual(ok["state"],"descriptive")
        self.assertEqual(Decimal(ok["distribution"]["reference_q25"]),Decimal("1"))
        self.assertEqual(ok["target_daily_ranks"][0]["equal"],1)
        self.assertIsNone(ok["target_daily_ranks"][-1]["below"])
        self.assertEqual(ok["paired_numeric_days"],5)

    def test_fictional_separate_coverage_passes_but_disjoint_numeric_support_must_abstain(self):
        a=[{"date":f"2024-01-{i:02d}","value":None if i>5 else str(i),
            "status":"missing" if i>5 else "reported"} for i in range(1,8)]
        b=[{"date":f"2024-01-{i+7:02d}","value":None if i<3 else str(i),
            "status":"trace" if i<3 else "reported"} for i in range(1,8)]
        out=h.summarize(a,b)
        self.assertEqual((out["reference_numeric"],out["target_numeric"],out["paired_numeric_days"]),(5,5,3))
        self.assertEqual(out["state"],"insufficient_numeric_coverage")
        self.assertIsNone(out["distribution"])
        self.assertEqual(out["target_daily_ranks"],[])
        self.assertEqual([x["reference_date"] for x in out["matching_slots"] if x["included"]],
                         ["2024-01-03","2024-01-04","2024-01-05"])

    def test_archived_prcp_does_not_use_unpaired_numeric_days(self):
        source=d.offline()
        current=d.compare(source,list(d.STATIONS),"2024-01-08","2024-01-14","PRCP")
        report=h.apply(source,current,{"start":"2024-01-01","end":"2024-01-07"})
        ny,bos=report["by_station"]
        self.assertEqual((ny["reference_numeric"],ny["target_numeric"],ny["paired_numeric_days"]),(6,6,5))
        self.assertEqual((bos["reference_numeric"],bos["target_numeric"],bos["paired_numeric_days"]),(7,6,6))
        self.assertEqual(Decimal(ny["distribution"]["median_difference"]),Decimal("5.6"))
        self.assertEqual(Decimal(bos["distribution"]["median_difference"]),Decimal("8.25"))
        thu=ny["target_daily_ranks"][3]
        self.assertEqual((thu["date"],Decimal(thu["value"]),thu["paired_numeric"],thu["below"]),("2024-01-11",Decimal(0),False,None))

    def test_overlap_and_misaligned_weekdays_refused(self):
        source=d.offline()
        result=d.compare(source,[d.STATIONS[0]],"2024-01-08","2024-01-14","PRCP")
        for start,end in [("2024-01-03","2024-01-09"),("2024-01-01","2024-01-06")]:
            with self.assertRaises(ValueError):
                h.apply(source,result,{"start":start,"end":end})
