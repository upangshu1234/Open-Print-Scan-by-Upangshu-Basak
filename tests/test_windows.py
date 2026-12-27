"""Cross-platform unit tests for OpenPrintScan Windows Edition backends."""

from __future__ import annotations

import json
import unittest

from windows import backends_win as wb


class TestWindowsBackends(unittest.TestCase):
    def test_ps_quote(self) -> None:
        self.assertEqual(wb.ps_quote("Brother DCP-T310"), "'Brother DCP-T310'")
        self.assertEqual(wb.ps_quote("O'Brien's Printer"), "'O''Brien''s Printer'")

    def test_parse_printers_json_and_default(self) -> None:
        sample = json.dumps([
            {"Name": "HP_WiFi", "PortName": "IP_192.168.1.40", "DriverName": "Microsoft IPP", "PrinterStatus": "Normal", "Shared": False, "Default": False},
            {"Name": "Brother DCP-T310", "PortName": "USB001", "DriverName": "Brother DCP-T310", "PrinterStatus": "Normal", "Shared": False, "Default": True},
        ])
        prns = wb.parse_printers_json(sample)
        self.assertEqual(len(prns), 2)
        self.assertEqual(prns[0].name, "Brother DCP-T310")
        self.assertTrue(prns[0].is_default)
        self.assertFalse(prns[0].is_network)
        self.assertEqual(prns[1].name, "HP_WiFi")
        self.assertTrue(prns[1].is_network)

    def test_parse_single_printer_dict(self) -> None:
        sample = json.dumps({"Name": "Office", "PortName": "WSD-123", "PrinterStatus": "Offline"})
        prns = wb.parse_printers_json(sample)
        self.assertEqual(len(prns), 1)
        self.assertEqual(prns[0].state, "disabled")
        self.assertTrue(prns[0].is_network)

    def test_parse_jobs_json(self) -> None:
        sample = json.dumps({"ID": 12, "PrinterName": "Brother DCP-T310", "DocumentName": "Invoice.pdf", "UserName": "alice", "JobStatus": "Printing", "TotalPages": 3})
        jobs = wb.parse_jobs_json(sample)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].job_id, "12")
        self.assertEqual(jobs[0].document, "Invoice.pdf")

    def test_parse_wia_scanners_prioritizes_real(self) -> None:
        sample = json.dumps([
            {"DeviceID": "cam-1", "Name": "Integrated Webcam", "Manufacturer": "Generic", "Type": 2},
            {"DeviceID": "wia-1", "Name": "Brother DCP-T310 LAN", "Manufacturer": "Brother", "Type": 1},
        ])
        scns = wb.parse_wia_scanners_json(sample)
        self.assertEqual(len(scns), 2)
        self.assertEqual(scns[0].name, "Brother DCP-T310 LAN")
        self.assertFalse(scns[0].is_virtual)
        self.assertTrue(scns[1].is_virtual)
        self.assertIn("Camera", scns[1].display_label())

    def test_parse_netsh_wifi(self) -> None:
        raw = "    Name                   : Wi-Fi\n    State                  : connected\n    SSID                   : HomeFiber_5G\n"
        self.assertEqual(wb.parse_netsh_wifi(raw), "Connected to Wi-Fi: HomeFiber_5G")
        self.assertEqual(wb.parse_netsh_wifi("    State : disconnected\n"), "Wi-Fi / LAN ready")

    def test_redact_windows_paths_and_report(self) -> None:
        out = wb.redact_windows_paths(r"Saved C:\Users\upangshu\Documents\secret.pdf")
        self.assertNotIn("upangshu", out.lower())
        self.assertIn("~", out)
        rep = wb.build_diagnostic_report([], [], 0)
        self.assertIn("Windows", rep)
        self.assertIn("Scanners (real): 0", rep)


if __name__ == "__main__":
    unittest.main()
