import unittest

from usiar.providers import ProviderError, _parse_json_object


class ProviderParsingTests(unittest.TestCase):
    def test_parses_plain_json(self):
        self.assertEqual(_parse_json_object('{"hypotheses": []}'), {"hypotheses": []})

    def test_parses_json_fence(self):
        self.assertEqual(_parse_json_object('json\n{"candidates": []}\n'), {"candidates": []})

    def test_rejects_non_object(self):
        with self.assertRaises(ProviderError):
            _parse_json_object('[1, 2, 3]')


if __name__ == "__main__":
    unittest.main()
