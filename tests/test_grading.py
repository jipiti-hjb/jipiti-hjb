import unittest

from jipiti.grading import cci


class CciTests(unittest.TestCase):
    def test_cci_uses_slankamenac_weights(self):
        self.assertEqual(cci(["I"]), 8.7)
        self.assertEqual(cci(["IIIa"]), 26.2)
        self.assertEqual(cci([]), 0.0)
        self.assertEqual(cci(["V"]), 100.0)


if __name__ == "__main__":
    unittest.main()
