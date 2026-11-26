import csv
import json
import sys
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from limpar_dados import DataError, clean, normalize_process, parse_money, parse_source_date, payment_deadline


class RiskyRulesTests(unittest.TestCase):
    def test_normalizes_unformatted_cnj(self):
        self.assertEqual(normalize_process("00234562120208260053"), "0023456-21.2020.8.26.0053")

    def test_rejects_malformed_process_instead_of_guessing(self):
        for value in ("12345", "0023456A2120208260053", "٠٠٢٣٤٥٦٢١٢٠٢٠٨٢٦٠٠٥٣"):
            with self.subTest(value=value), self.assertRaises(DataError):
                normalize_process(value)

    def test_parses_brazilian_money_exactly(self):
        self.assertEqual(parse_money("2.500,50"), Decimal("2500.50"))
        self.assertEqual(parse_money("45.000,00"), Decimal("45000.00"))

    def test_rejects_ambiguous_or_overprecise_money(self):
        with self.assertRaises(DataError):
            parse_money("1,2.3")
        with self.assertRaises(DataError):
            parse_money("1.001")

    def test_deadline_cutoff_is_inclusive_on_april_second(self):
        self.assertEqual(payment_deadline(date(2025, 4, 2)), date(2026, 12, 31))
        self.assertEqual(payment_deadline(date(2025, 4, 3)), date(2027, 12, 31))

    def test_timestamp_keeps_civil_date_from_written_offset(self):
        self.assertEqual(parse_source_date("2025-04-02T23:30:00-03:00"), date(2025, 4, 2))

    def test_brazilian_day_first_date_is_parsed_explicitly(self):
        self.assertEqual(parse_source_date("10/04/2025"), date(2025, 4, 10))

    def test_real_case_outputs_revisions_quarantine_and_reconciliation(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "saida"
            summary = clean(ROOT / "dados/originais/case-candidato/dados", out)
            self.assertEqual(summary["registros"]["pagamentos_validos"], 8)
            self.assertEqual(summary["registros"]["pagamentos_rejeitados"], 3)
            self.assertEqual(summary["registros"]["eventos_auditados_como_duplicados_ou_substituidos"], 2)
            with (out / "pagamentos_limpos.csv").open(encoding="utf-8", newline="") as f:
                payments = {row["evento_id"]: row for row in csv.DictReader(f)}
            self.assertEqual(payments["ev-001"]["valor"], "15500.00")
            self.assertEqual(payments["ev-007"]["valor_liquido"], "-5000.00")
            with (out / "conciliacao_hub_tribunal.csv").open(encoding="utf-8", newline="") as f:
                reconciled = {row["numero_processo"]: row for row in csv.DictReader(f)}
            self.assertEqual(reconciled["0012345-10.2019.8.26.0053"]["divergencias"], "prazo_pagamento")
            self.assertEqual(reconciled["0023456-21.2020.8.26.0053"]["valor_face_tribunal"], "30000.00")
            self.assertEqual(reconciled["0067890-65.2016.8.26.0053"]["status_data_apresentacao"],
                             "somente_apresentacoes")
            with (out / "precatorios_limpos.csv").open(encoding="utf-8", newline="") as f:
                master = {row["numero_processo"]: row for row in csv.DictReader(f)}
            missing_from_hub = master["0067890-65.2016.8.26.0053"]
            self.assertEqual(missing_from_hub["apresentado_em"], "2023-12-31")
            self.assertEqual(missing_from_hub["prazo_calculado"], "2025-12-31")
            self.assertEqual(missing_from_hub["fonte_data_apresentacao"], "apresentacoes.json")


if __name__ == "__main__":
    unittest.main()
