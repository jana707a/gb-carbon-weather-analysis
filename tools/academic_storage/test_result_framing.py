"""Offline tests for the two-result psql stdout contract."""

import unittest
from decimal import Decimal

from export import decode_capture_results


class CaptureFramingTests(unittest.TestCase):
    def test_one_object_per_line(self):
        self.assertEqual(
            decode_capture_results(b'{"carbon":[1]}\n{"carbon":[[1]]}\n'),
            ({"carbon": [1]}, {"carbon": [[1]]}),
        )

    def test_postgres_style_multiline_results_preserve_decimals(self):
        output = (
            b' \r\n{"weather":[{"value":2220.0900}, \r\n {"value":null}]}'
            b'\n\t{\n "weather": [[2220.0900],\n [null]]\n}\r\n '
        )
        self.assertGreater(len(output.splitlines()), 2)
        extracted, verified = decode_capture_results(output)
        self.assertEqual(extracted, {"weather": [{"value": Decimal("2220.0900")}, {"value": None}]})
        self.assertEqual(verified, {"weather": [[Decimal("2220.0900")], [None]]})
        self.assertEqual(verified["weather"][0][0].as_tuple().exponent, -4)

    def test_malformed_results_are_sanitized(self):
        for number, output in (
            (1, b'{"payload_marker":oops}\n{}'),
            (2, b'{}\n{"payload_marker":]}'),
        ):
            with self.subTest(result=number):
                with self.assertRaisesRegex(ValueError, f"Malformed or truncated central JSON result {number}") as err:
                    decode_capture_results(output)
                self.assertNotIn("payload_marker", str(err.exception))

    def test_truncated_second_result(self):
        with self.assertRaisesRegex(ValueError, "truncated central JSON result 2"):
            decode_capture_results(b'{}\n{"rows": [')

    def test_missing_result(self):
        for number, output in ((1, b" \r\n\t"), (2, b"{}\n ")):
            with self.subTest(result=number):
                with self.assertRaisesRegex(ValueError, f"Missing central JSON result {number}"):
                    decode_capture_results(output)

    def test_additional_result_or_text(self):
        for extra in (b"{}", b"client message"):
            with self.subTest(extra=extra):
                with self.assertRaisesRegex(ValueError, "Unexpected output after two central JSON results"):
                    decode_capture_results(b"{}\n{}\n" + extra)

    def test_identity_failure_marker(self):
        with self.assertRaisesRegex(ValueError, "identity guard failed; zero data SELECTs"):
            decode_capture_results(b"\r\n IDENTITY_GUARD_FAILED\r\n")
        with self.assertRaisesRegex(ValueError, "Malformed or truncated central JSON result 1"):
            decode_capture_results(b"IDENTITY_GUARD_FAILED\n{}")

    def test_non_object_result(self):
        with self.assertRaisesRegex(ValueError, "JSON result 2 must be an object"):
            decode_capture_results(b"{}\n[]")

    def test_nonstandard_numbers_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Invalid central JSON result 1"):
            decode_capture_results(b'{"amount":NaN}\n{}')

    def test_invalid_utf8(self):
        with self.assertRaisesRegex(ValueError, "not valid UTF-8"):
            decode_capture_results(b'{}\n{"value":"\xff"}')


if __name__ == "__main__":
    unittest.main()
