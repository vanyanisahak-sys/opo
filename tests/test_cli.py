import unittest

from usiar.cli import build_parser


class CliParserTests(unittest.TestCase):
    def test_research_defaults_include_safe_opt_ins(self):
        args = build_parser().parse_args(["research", "case.json"])
        self.assertFalse(args.include_source_context)
        self.assertIsNone(args.verify_image)
        self.assertIsNone(args.test_argv_json)
        self.assertEqual(args.verify_timeout, 300)

    def test_research_accepts_explicit_isolated_verification(self):
        args = build_parser().parse_args([
            "research", "case.json", "--verify-image", "python:3.13-slim@sha256:" + "a" * 64,
            "--test-argv-json", '["pytest", "-q"]', "--verify-timeout", "60",
        ])
        self.assertEqual(args.test_argv_json, '["pytest", "-q"]')
        self.assertEqual(args.verify_timeout, 60)


if __name__ == "__main__":
    unittest.main()
