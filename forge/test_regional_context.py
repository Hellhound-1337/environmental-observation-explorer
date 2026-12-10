"""Additional bounded region, held-window, and cross-region tests."""
import unittest
import station_data as d
import regional_context as geo
import reference_distribution as h

class Pacific(unittest.TestCase):
    def test_four_explicit_stations_in_metric_query(self):
        actual=d.noaa_query(list(d.NOAA_STATIONS),"2026-11-02","2026-11-29")
        for ident in d.NOAA_STATIONS:self.assertIn(ident,actual)
        self.assertIn("units=metric",actual)
        with self.assertRaises(ValueError):
            d.noaa_query(["USW00000000"],"2026-11-02","2026-11-29")

    def test_generalized_regions(self):
        sites=[d.station("ALPHA","Fictional boundary","32","-125"),
               d.station("BETA","Fictional outside","31","-120"),d.station("GAMMA","Unknown","","")]
        self.assertEqual(geo.overlay("pacific",sites)["station_membership"],
                         {"ALPHA":"within","BETA":"outside","GAMMA":"unknown"})
        with self.assertRaises(ValueError):geo.overlay([],sites)

    def test_reference_never_moves_with_target_values(self):
        old=[dict(date=f"2026-11-{i:02}",value=str(i)) for i in range(1,15)]
        held=[dict(date=f"2026-11-{i:02}",value=str(i-14)) for i in range(15,29)]
        actual=h.held_window_span(old,held)
        altered=h.held_window_span(old,[dict(x,value="500") for x in held])
        self.assertEqual(actual["thresholds"],altered["thresholds"])
        self.assertEqual((actual["outside_p10_p90"],actual["outside_minmax"]),(4,0))
        self.assertEqual((altered["outside_p10_p90"],altered["outside_minmax"]),(14,14))
        self.assertEqual(h.held_window_span(old,[dict(x,value=None) for x in held])["state"],"insufficient_numeric_coverage")
