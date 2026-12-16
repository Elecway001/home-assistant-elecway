"""Product serial parsing can be checked without a running HA installation."""
import importlib.util
from pathlib import Path
import unittest

_spec = importlib.util.spec_from_file_location(
    "ct_identity", Path(__file__).parents[1] / "custom_components/elecway/ct_identity.py"
)
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
ct_product_serial = _module.ct_product_serial


class TestCtProductSerial(unittest.TestCase):
    def test_original_c3_payload_uses_auth_domain_not_bluetooth_mac(self):
        payload = {"id": "shellypro4pm-CT25101800061", "auth_domain": "CT25101800061",
                   "mac": "24EC4AA3BB3A", "model": "SPSW-004PE16EU"}
        self.assertEqual(ct_product_serial(payload), "CT25101800061")

    def test_existing_saved_device_id_can_recover_serial(self):
        self.assertEqual(ct_product_serial({"id":"shellypro4pm-CT25090100001"}),"CT25090100001")

    def test_explicit_serial_fields(self):
        for key in ("serial", "serial_number", "sn"):
            with self.subTest(key=key):
                self.assertEqual(ct_product_serial({key:" ct25101800061 "}),"CT25101800061")

    def test_mac_only_compatibility_metadata_is_not_product_serial(self):
        for payload in (
            {"mac":"24EC4AA3BB3A"},
            {"id":"shellypro4pm-24ec4aa3bb3a","auth_domain":"shellypro4pm-24ec4aa3bb3a"},
            {"id":"elecway-3ct150-b54e4d800e0"},
            {"auth_domain":"CT"},
            {"auth_domain":"CT bad serial"},
        ):
            with self.subTest(payload=payload):
                self.assertIsNone(ct_product_serial(payload))


if __name__ == "__main__":
    unittest.main()
