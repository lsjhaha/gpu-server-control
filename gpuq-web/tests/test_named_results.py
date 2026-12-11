from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"backend"))
from result_lineage import named_series


class NamedResultsTest(unittest.TestCase):
    def test_settings_share_steps_and_keep_seeds_distinct(self):
        matrix = {"setting":["A","B"],"task":["accuracy","loss"]}
        lineage = {"axis":"setting","task_axis":"task","settings":{"A":{"label":"arm/seed"},"B":{"label":"arm_seed"}}}
        cells = [({"setting":key,"task":tag},{"series":{tag:points}}) for key,tag,points in [
            ("A","accuracy",[[12,90],[8,88]]),("A","loss",[[8,0.4]]),("B","accuracy",[[12,91]])]]
        runs = named_series(lineage,matrix,cells)
        self.assertEqual(len(runs),2)
        self.assertEqual(runs['arm_seed'],{'accuracy':[(8,88),(12,90)],'loss':[(8,0.4)]})
        with self.assertRaises(ValueError):
            named_series(lineage,matrix,cells+[({"setting":"A","task":"accuracy"},{"series":{"accuracy":[[8,75]]}})])
