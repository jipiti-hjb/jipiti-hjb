"""Unit tests for jipiti.ingestion."""

import tempfile
import unittest
from pathlib import Path

from jipiti.ingestion import (
    make_doc_id,
    parse_case_file,
    parse_case_xml,
    parse_relative_timestamp,
)


class TestTimestampParsing(unittest.TestCase):
    def test_relative_timestamp_variants(self):
        # Format 1: D+10 06:29:00
        res = parse_relative_timestamp("D+10 06:29:00")
        self.assertIsNotNone(res)
        assert res is not None
        day, hour = res
        self.assertEqual(day, 10)
        self.assertAlmostEqual(hour, 10 * 24.0 + 6 + 29 / 60.0)

        # Format 2: D+10T10:22:00
        res = parse_relative_timestamp("D+10T10:22:00")
        self.assertIsNotNone(res)
        assert res is not None
        day, hour = res
        self.assertEqual(day, 10)
        self.assertAlmostEqual(hour, 10 * 24.0 + 10 + 22 / 60.0)

        # Format 3: D+7-09:39
        res = parse_relative_timestamp("D+7-09:39")
        self.assertIsNotNone(res)
        assert res is not None
        day, hour = res
        self.assertEqual(day, 7)
        self.assertAlmostEqual(hour, 7 * 24.0 + 9 + 39 / 60.0)

        # Negative offset: D-3 08:41:00
        res = parse_relative_timestamp("D-3 08:41:00")
        self.assertIsNotNone(res)
        assert res is not None
        day, hour = res
        self.assertEqual(day, -3)
        self.assertAlmostEqual(hour, -3 * 24.0 + 8 + 41 / 60.0)

        # Date only: D-1 and D+0
        res = parse_relative_timestamp("D-1")
        self.assertIsNotNone(res)
        self.assertEqual(res, (-1, -24.0))

        res = parse_relative_timestamp("D+0")
        self.assertIsNotNone(res)
        self.assertEqual(res, (0, 0.0))

        # Invalid or empty
        self.assertIsNone(parse_relative_timestamp(""))
        self.assertIsNone(parse_relative_timestamp(None))
        self.assertIsNone(parse_relative_timestamp("INVALID_TIMESTAMP"))


class TestDocumentIdentity(unittest.TestCase):
    def test_document_id_fits_fhir_limit_for_long_case_ids(self):
        doc_id = make_doc_id("X" * 64, 12, "INP.Epikriza", "obsah", "D+3 08:00:00")
        self.assertLessEqual(len(doc_id), 64)
        self.assertIn("-D012-", doc_id)


class TestXmlIngestion(unittest.TestCase):
    MINIMAL_XML = """<?xml version="1.0" encoding="utf-8"?>
    <PatientDocuments>
        <Operation op_start="D+0 08:00:00" op_end="D+0 12:00:00" DTPrijeti="D-1 14:00:00" DTPropusteni="D+5 10:00:00">
            <REDCap dg="C25.0" />
            <Document TypDokumentu="OPE.Protokol" DateStart="D+0 08:00:00" DateEnd="D+0 12:00:00" Reason="Operace">
                <Metadata>
                    <Item Key="Dokument">12345</Item>
                </Metadata>
                <Note></Note>
                <Content>Pacient [muž, 62 let] podstoupil výkon.
Název operace: Hemipankreatoduodenektomie
DG: C25.0 - Zhoubný novotvar hlavy slinivky břišní.
Text s diakritikou: příliš žluťoučký kůň úpěl ďábelské ódy.
NBSP test: 100\u00a0mg a 5\u00a0ml.
                </Content>
            </Document>
            <Document TypDokumentu="INP.Epikriza" DateStart="D+1 09:00:00" DateEnd="D+1 09:30:00">
                <Content>Pobyt: standardní oddělení</Content>
            </Document>
        </Operation>
    </PatientDocuments>
    """

    def test_parse_from_string_and_content_preservation(self):
        case = parse_case_xml(self.MINIMAL_XML, case_id="CASE-001")
        self.assertEqual(case.case_id, "CASE-001")
        self.assertEqual(case.episode_id, "CASE-001")
        self.assertEqual(case.sex, "muž")
        self.assertEqual(case.age, 62)
        self.assertEqual(case.diagnosis_code, "C25.0")
        self.assertEqual(case.operation_titles, ["Hemipankreatoduodenektomie"])
        self.assertEqual(len(case.documents), 2)

        # Verify exact text content preservation (accents, NBSP)
        doc0 = case.documents[0]
        self.assertIn("příliš žluťoučký kůň úpěl ďábelské ódy", doc0.content)
        self.assertIn("100\u00a0mg", doc0.content)
        self.assertEqual(doc0.metadata.get("Dokument"), "12345")
        self.assertFalse(doc0.retrieve_failed)

        # Primary operation doc convenience
        prim = case.primary_operation_doc()
        self.assertIsNotNone(prim)
        assert prim is not None
        self.assertEqual(prim.typ_dokumentu, "OPE.Protokol")

    def test_parse_from_bytes(self):
        case = parse_case_xml(self.MINIMAL_XML.encode("utf-8"), case_id="CASE-BYTES")
        self.assertEqual(case.case_id, "CASE-BYTES")
        self.assertEqual(case.sex, "muž")

    def test_parse_from_path(self):
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix="_documents.xml", delete=False) as f:
            f.write(self.MINIMAL_XML)
            f_path = Path(f.name)
        try:
            case = parse_case_xml(f_path, case_id="CASE-PATH")
            self.assertEqual(case.case_id, "CASE-PATH")
            self.assertEqual(case.sex, "muž")

            # test parse_case_file
            case2 = parse_case_file(f_path)
            self.assertEqual(case2.sex, "muž")
        finally:
            if f_path.exists():
                f_path.unlink()

    def test_rejects_wrong_root(self):
        bad_xml = "<InvalidRoot><Operation /></InvalidRoot>"
        with self.assertRaises(ValueError) as ctx:
            parse_case_xml(bad_xml)
        self.assertIn("PatientDocuments", str(ctx.exception))

    def test_rejects_missing_operation(self):
        bad_xml = "<PatientDocuments></PatientDocuments>"
        with self.assertRaises(ValueError) as ctx:
            parse_case_xml(bad_xml)
        self.assertIn("Operation", str(ctx.exception))

    def test_retrieve_failed_flag(self):
        xml = """<PatientDocuments>
            <Operation op_start="D+0">
                <Document TypDokumentu="LAB.Metoda">
                    <Note>Retrieve failed for document 999</Note>
                    <Content></Content>
                </Document>
            </Operation>
        </PatientDocuments>"""
        case = parse_case_xml(xml, case_id="RETRIEVE-FAIL")
        self.assertEqual(len(case.documents), 1)
        self.assertTrue(case.documents[0].retrieve_failed)
        self.assertFalse(case.documents[0].has_content)

    def test_anamneza_deduplication(self):
        xml = """<PatientDocuments>
            <Operation op_start="D+0">
                <Document TypDokumentu="PAC.Anamneza" DateStart="D-1">
                    <Content>Základní anamnéza:
                    Pacient bez alergií, hypertenze kompenzovaná.
                    </Content>
                </Document>
                <Document TypDokumentu="PAC.Anamneza" DateStart="D-1">
                    <Content>Anamnéza:
                    Pacient bez alergií, hypertenze kompenzovaná.
                    </Content>
                </Document>
            </Operation>
        </PatientDocuments>"""
        case = parse_case_xml(xml, case_id="ANAM-CASE")
        self.assertEqual(len(case.documents), 2)
        self.assertFalse(case.documents[0].is_duplicate)
        self.assertTrue(case.documents[1].is_duplicate)

    def test_stay_stitching_and_los(self):
        # Stitched admission at D-2 and discharge at D+15 across successive hospital notes
        xml = """<PatientDocuments>
            <Operation op_start="D+0" DTPrijeti="D+0" DTPropusteni="D+5">
                <Document TypDokumentu="INP.HospZprava" DateStart="D-2">
                    <Metadata>
                        <Item Key="DTPrijeti">D-2 10:00:00</Item>
                        <Item Key="DTPropusteni">D+2 12:00:00</Item>
                    </Metadata>
                    <Content>Pobyt: JIP</Content>
                </Document>
                <Document TypDokumentu="INP.ZaverecnaZprava" DateStart="D+15">
                    <Metadata>
                        <Item Key="DTPrijeti">D+2 12:00:00</Item>
                        <Item Key="DTPropusteni">D+15 11:00:00</Item>
                    </Metadata>
                    <Content>Pobyt: standard</Content>
                </Document>
            </Operation>
        </PatientDocuments>"""
        case = parse_case_xml(xml, case_id="STITCH-CASE")
        self.assertEqual(case.admit_day, -2)
        self.assertEqual(case.discharge_day, 15)
        # LOS: D-2 to D+15 inclusive is 15 - (-2) + 1 = 18 days
        self.assertEqual(case.true_los_days, 18)

    def test_convenience_methods_and_reoperations(self):
        xml = """<PatientDocuments>
            <Operation op_start="D+0 08:00:00" Split="TRAIN">
                <Document TypDokumentu="OPE.Protokol" DateStart="D+0 08:00:00">
                    <Content>Název operace: Primární resekce</Content>
                </Document>
                <Document TypDokumentu="OPE.Protokol" DateStart="D+3 10:00:00">
                    <Content>Název operace: Revize a laváž</Content>
                </Document>
                <Document TypDokumentu="INP.Epikriza" DateStart="D+1 09:00:00">
                    <Content>Pobyt: JIP. Stav stabilizovaný.</Content>
                </Document>
            </Operation>
        </PatientDocuments>"""
        case = parse_case_xml(xml, case_id="CASE-REOP")
        self.assertNotIn("TRAIN", case.operation_titles)
        self.assertEqual(case.split, "TRAIN")
        self.assertIn("Primární resekce", case.operation_titles)
        self.assertIn("Revize a laváž", case.operation_titles)

        # Primary vs reoperation
        prim = case.primary_operation_doc()
        self.assertIsNotNone(prim)
        assert prim is not None
        self.assertEqual(prim.day_offset, 0)

        reops = case.reoperation_docs()
        self.assertEqual(len(reops), 1)
        self.assertEqual(reops[0].day_offset, 3)

        # docs_of, content_of, full_text
        self.assertEqual(len(case.docs_of("ope.protokol")), 2)
        self.assertEqual(len(case.docs_of("INP.Epikriza")), 1)
        self.assertIn("Stav stabilizovaný", case.content_of("inp.epikriza"))
        self.assertIn("Primární resekce", case.full_text())

    def test_guess_case_id_fallback(self):
        xml = """<PatientDocuments>
            <Operation op_start="D+0">
                <Document TypDokumentu="INP.Zprava">
                    <Content>Číslo pacienta: SYN-9999 hospitalizován.</Content>
                </Document>
            </Operation>
        </PatientDocuments>"""
        case = parse_case_xml(xml)
        self.assertEqual(case.case_id, "SYN-9999")

    def test_type_error_on_invalid_xml_source(self):
        with self.assertRaises(TypeError):
            parse_case_xml(12345)  # type: ignore


if __name__ == "__main__":
    unittest.main()
