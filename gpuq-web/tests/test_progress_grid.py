from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from progress_grid import build_grid, measurement, validate_progress


class ProgressGridTests(unittest.TestCase):
    def test_twenty_by_nine_with_stage_and_seed_facets(self):
        dims={"method":list(range(9)),"seed":[1,2],"aoi":list(range(20))}
        plan={"matrix":dims,"stages":{"infer":{},"eval":{}},"progress_view":{"row":"aoi","column":"method"}}
        stages=[{"id":2*v+i,"variant":v,"name":name,"state":"completed" if i==0 and v//40!=5 else "queued"}
                for v in range(360) for i,name in enumerate(plan["stages"])]
        grid=build_grid(plan,stages)
        self.assertEqual(len(grid["sheets"]),4)
        s=grid["sheets"][0]
        self.assertEqual((s["complete_rows"],s["complete_cells"]),(0,160))
        self.assertEqual([r["done"] for r in s["rows"]],[8]*20)
        self.assertEqual(s["rows"][0]["cells"][5],400)
        ids=[v for sheet in grid["sheets"] for r in sheet["rows"] for v in r["cells"]]
        self.assertEqual(len(set(ids)),720)

    def test_reporting_units_and_unknown_zero(self):
        stage=SimpleNamespace(results={"series":{"loss":[[37,.68]]},"metrics":{"pct":12.5,"size":48,"epoch":0}})
        job=SimpleNamespace(progress_current=0,progress_total=0,progress_observed=False)
        self.assertIsNone(measurement(stage,job,{})["current"])
        job.progress_observed=True
        self.assertEqual(measurement(stage,job,{"unit":"帧"})["current"],0)
        self.assertEqual(measurement(stage,None,{"tag":"loss","read":"step","unit":"step"})["current"],37)
        self.assertEqual(measurement(stage,None,{"tag":"epoch","unit":"epoch","total_tag":"size"}),{"current":0,"unit":"epoch","total":48})
        self.assertEqual(measurement(stage,None,{"tag":"pct","unit":"%"}),{"current":12.5,"unit":"%","total":100})
        with self.assertRaises(ValueError):
            validate_progress({"matrix":{"a":[1]},"progress_view":{"row":"a","column":"a"},"stages":{"x":{}}})
