import ctypes as c
import sys
import unittest
from xml.etree import ElementTree as ET

from scripts.store_identity import render, validate


class StoreIdentityTests(unittest.TestCase):
    def test_profiles_are_distinct(self):
        for target, other in [("Preview", "Release"), ("Release", "Preview")]:
            data = render(target, "1.8.0.0")
            validate(data, target, "1.8.0.0")
            with self.assertRaises(ValueError):
                validate(data, other, "1.8.0.0")
            with self.assertRaises(ValueError):
                validate(data, target, "1.8.1.0")
            self.assertNotIn(b"@VERSION@", data)
            for old, new in [(b'Enabled="false"', b'Enabled="true"'),
                             (b"TxtSenseStartup", b"Other"), (b"windows.startupTask", b"wrong")]:
                with self.assertRaises(ValueError):
                    validate(data.replace(old, new), target, "1.8.0.0")
            self.assertIn(b"Microsoft.VCLibs.140.00.UWPDesktop", data)

    @unittest.skipUnless(sys.platform == "win32", "Requires Windows package identity API")
    def test_partner_center_family(self):
        class PackageId(c.Structure):
            _fields_ = [("reserved", c.c_uint32), ("architecture", c.c_uint32),
                        ("version", c.c_uint64), ("name", c.c_wchar_p),
                        ("publisher", c.c_wchar_p), ("resource", c.c_wchar_p),
                        ("publisher_id", c.c_wchar_p)]

        root = ET.fromstring(render("Release", "1.8.0.0"))
        self.assertEqual(root.findtext("{*}Properties/{*}PublisherDisplayName"), "Siddharth Khodke")
        identity = root.find("{*}Identity")
        pkg = PackageId(0, 9, 0, identity.get("Name"), identity.get("Publisher"), "", None)
        family = c.create_unicode_buffer(128)
        length = c.c_uint32(len(family))
        status = c.windll.kernel32.PackageFamilyNameFromId(c.byref(pkg), c.byref(length), family)
        self.assertEqual(status, 0)
        self.assertEqual(family.value, "SiddharthKhodke.TxtSense_21m78eeqg52z2")
