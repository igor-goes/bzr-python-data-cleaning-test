"""Limpeza reproduzível dos arquivos do case BZR Group (Python 3.10+)."""
from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable

CENT = Decimal("0.01")
CNJ_DIGITS = 20


class DataError(ValueError):
    """Erro de dado que deve ir para quarentena, não ser ignorado."""


def normalize_process(value: Any) -> str:
    """Retorna o formato CNJ quando há exatamente 20 dígitos ASCII."""
    if value is None:
        raise DataError("processo ausente")
    raw = str(value).strip()
    if not re.fullmatch("[0-9.\\s-]+", raw):
        raise DataError("processo contém caracteres inesperados")
    digits = re.sub(r"[^0-9]", "", raw)
    if len(digits) != CNJ_DIGITS:
        raise DataError(f"processo deve conter 20 dígitos CNJ; encontrados {len(digits)}")
    return f"{digits[:7]}-{digits[7:9]}.{digits[9:13]}.{digits[13]}.{digits[14:16]}.{digits[16:20]}"


def parse_money(value: Any) -> Decimal:
    """Converte decimal JSON ou formatos 1234.56 / 1.234,56 sem usar float."""
    if value is None or isinstance(value, bool):
        raise DataError("valor ausente ou inválido")
    if isinstance(value, Decimal):
        amount = value
    elif isinstance(value, (int, float)):
        amount = Decimal(str(value))
    else:
        raw = str(value).strip().replace("R$", "").replace(" ", "")
        if not raw:
            raise DataError("valor vazio")
        if "," in raw:
            if not re.fullmatch(r"-?(?:\d+|\d{1,3}(?:\.\d{3})+),\d{1,2}", raw):
                raise DataError(f"valor brasileiro inválido: {value!r}")
            raw = raw.replace(".", "").replace(",", ".")
        elif not re.fullmatch(r"-?\d+(?:\.\d+)?", raw):
            raise DataError(f"valor inválido: {value!r}")
        try:
            amount = Decimal(raw)
        except InvalidOperation as exc:
            raise DataError(f"valor inválido: {value!r}") from exc
    if not amount.is_finite():
        raise DataError("valor não finito")
    quantized = amount.quantize(CENT)
    if quantized != amount:
        raise DataError("valor tem mais de duas casas decimais")
    return quantized


def parse_source_date(value: Any) -> date:
    """Lê data ISO ou timestamp ISO preservando a data civil escrita na origem."""
    if not isinstance(value, str) or not value.strip():
        raise DataError("data ausente")
    raw = value.strip()
    try:
        return date.fromisoformat(raw)
    except ValueError:
        pass
    try:
        # A hora e o offset são preservados no dado de origem; para a regra anual,
        # usamos a data civil informada, sem deslocar silenciosamente para UTC.
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    try:
        return datetime.strptime(raw, "%d/%m/%Y").date()
    except ValueError as exc:
        raise DataError(f"data inválida: {value!r}") from exc


def payment_deadline(presented: date) -> date:
    """Regra do enunciado: até 02/04 => ano+1; depois => ano+2."""
    year = presented.year + (1 if (presented.month, presented.day) <= (4, 2) else 2)
    return date(year, 12, 31)


def normalized_name(value: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", ascii_text.casefold()).split())


def read_csv_rows(path: Path, encoding: str, delimiter: str | None = None,
                  required: set[str] | None = None) -> list[dict[str, str]]:
    text = path.read_bytes().decode(encoding)
    if delimiter is None:
        first_line = text.splitlines()[0] if text.splitlines() else ""
        delimiter = ";" if first_line.count(";") > first_line.count(",") else ","
    reader = csv.DictReader(text.splitlines(), delimiter=delimiter)
    if not reader.fieldnames:
        raise DataError(f"CSV sem cabeçalho: {path}")
    missing = (required or set()) - set(reader.fieldnames)
    if missing:
        raise DataError(f"colunas ausentes em {path}: {', '.join(sorted(missing))}")
    return [dict(row) for row in reader]


@dataclass(frozen=True)
class Payment:
    event_id: str
    process: str
    amount: Decimal
    paid_on: date
    kind: str
    updated_at: datetime
    source_index: int
    source_json: str

    @property
    def signed_amount(self) -> Decimal:
        return -self.amount if self.kind == "estorno" else self.amount

    def identity(self) -> tuple[Any, ...]:
        return (self.process, self.amount, self.paid_on, self.kind)


def parse_payment(raw: Any, index: int) -> Payment:
    if not isinstance(raw, dict):
        raise DataError("registro não é um objeto JSON")
    event_id = raw.get("evento_id")
    if not isinstance(event_id, str) or not event_id.strip():
        raise DataError("evento_id ausente")
    process = normalize_process(raw.get("processo"))
    amount = parse_money(raw.get("valor"))
    if amount <= 0:
        raise DataError("valor deve ser positivo; estorno deve vir positivo e ser identificado pelo tipo")
    kind = raw.get("tipo")
    if kind not in {"pagamento", "estorno"}:
        raise DataError(f"tipo não suportado: {kind!r}")
    paid_on = parse_source_date(raw.get("data_pagamento"))
    updated = raw.get("atualizado_em")
    if not isinstance(updated, str):
        raise DataError("atualizado_em ausente")
    try:
        updated_at = datetime.fromisoformat(updated.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DataError(f"atualizado_em inválido: {updated!r}") from exc
    if updated_at.tzinfo is None:
        raise DataError("atualizado_em sem fuso horário")
    return Payment(event_id.strip(), process, amount, paid_on, kind, updated_at, index, json.dumps(raw, ensure_ascii=False, default=str))


def write_csv(path: Path, rows: Iterable[dict[str, Any]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: str(value) if isinstance(value, Decimal) else value for key, value in row.items()})


def clean(input_dir: Path, output_dir: Path) -> dict[str, Any]:
    tribunal_path = input_dir / "tribunal.csv"
    hub_path = input_dir / "hub.csv"
    payments_path = input_dir / "pagamentos.json"
    presentations_path = input_dir / "apresentacoes.json"

    # O tribunal foi declarado UTF-8, mas seus bytes são Windows-1252.
    tribunal_bytes = tribunal_path.read_bytes()
    try:
        tribunal_text = tribunal_bytes.decode("utf-8-sig")
        tribunal_encoding = "utf-8-sig"
    except UnicodeDecodeError:
        tribunal_text = tribunal_bytes.decode("cp1252")
        tribunal_encoding = "cp1252 (detectado; documentação diz UTF-8)"
    first = tribunal_text.splitlines()[0]
    tribunal_delimiter = ";" if first.count(";") > first.count(",") else ","
    tribunal_reader = csv.DictReader(tribunal_text.splitlines(), delimiter=tribunal_delimiter)
    tribunal = list(tribunal_reader)
    if not tribunal_reader.fieldnames:
        raise DataError("tribunal.csv vazio ou sem cabeçalho reconhecível")
    missing = {"numero_processo", "ente_devedor", "valor_face"} - set(tribunal_reader.fieldnames)
    if missing:
        raise DataError(f"colunas ausentes em tribunal.csv: {', '.join(sorted(missing))}")

    try:
        presentation_rows = json.loads(
            presentations_path.read_text(encoding="utf-8-sig"),
            parse_float=Decimal, parse_int=Decimal,
        )
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise DataError(f"apresentacoes.json inválido: {exc}") from exc
    if not isinstance(presentation_rows, list):
        raise DataError("apresentacoes.json deve conter uma lista")

    presentations: dict[str, date] = {}
    ambiguous_presentations: set[str] = set()
    presentation_issues: list[dict[str, Any]] = []
    for index, raw in enumerate(presentation_rows, start=1):
        try:
            if not isinstance(raw, dict):
                raise DataError("registro não é um objeto JSON")
            process = normalize_process(raw.get("processo"))
            presented = parse_source_date(raw.get("apresentado_em"))
            if process in ambiguous_presentations:
                continue
            if process in presentations:
                if presentations[process] == presented:
                    presentation_issues.append({"registro": index, "processo": process,
                                                "motivo": "data de apresentação duplicada"})
                else:
                    presentations.pop(process)
                    ambiguous_presentations.add(process)
                    presentation_issues.append({"registro": index, "processo": process,
                                                "motivo": "datas de apresentação conflitantes; data não selecionada"})
                continue
            presentations[process] = presented
        except DataError as exc:
            presentation_issues.append({"registro": index,
                                        "processo": raw.get("processo", "") if isinstance(raw, dict) else "",
                                        "motivo": str(exc)})

    hub = read_csv_rows(hub_path, "utf-8-sig",
                        required={"processo", "ente", "valor_face", "apresentado_em", "prazo_pagamento"})
    hub_by_process: dict[str, dict[str, Any]] = {}
    hub_issues: list[dict[str, Any]] = []
    for line, row in enumerate(hub, start=2):
        try:
            process = normalize_process(row.get("processo"))
            amount = parse_money(row.get("valor_face"))
            presented = parse_source_date(row.get("apresentado_em"))
            reported_deadline = parse_source_date(row.get("prazo_pagamento"))
            calculated = payment_deadline(presented)
            if process in hub_by_process:
                raise DataError("processo duplicado no hub.csv")
            hub_by_process[process] = {"line": line, "name": row.get("ente", "").strip(), "amount": amount,
                                       "presented": presented, "reported_deadline": reported_deadline,
                                       "calculated_deadline": calculated, "deadline_mismatch": reported_deadline != calculated}
            if reported_deadline != calculated:
                hub_issues.append({"line": line, "process": process, "reason": "prazo informado difere da regra recalculada"})
        except DataError as exc:
            hub_issues.append({"line": line, "process": row.get("processo", ""), "reason": str(exc)})

    master: dict[str, dict[str, Any]] = {}
    tribunal_issues: list[dict[str, Any]] = []
    for line, row in enumerate(tribunal, start=2):
        try:
            process = normalize_process(row.get("numero_processo"))
            name = (row.get("ente_devedor") or "").strip()
            if not name:
                raise DataError("ente_devedor ausente")
            amount = parse_money(row.get("valor_face"))
            if process in master:
                raise DataError("processo duplicado no tribunal.csv")
            master[process] = {"line": line, "name": name, "amount": amount}
        except DataError as exc:
            tribunal_issues.append({"line": line, "process": row.get("numero_processo", ""), "reason": str(exc)})

    clean_master: list[dict[str, Any]] = []
    reconciliation: list[dict[str, Any]] = []
    for process in sorted(set(master) | set(hub_by_process) | set(presentations)):
        court = master.get(process)
        internal = hub_by_process.get(process)
        presentation = presentations.get(process)
        differences: list[str] = []
        if court and internal:
            if normalized_name(court["name"]) != normalized_name(internal["name"]):
                differences.append("ente_devedor")
            if court["amount"] != internal["amount"]:
                differences.append("valor_face")
            if internal["deadline_mismatch"]:
                differences.append("prazo_pagamento")
            if presentation and presentation != internal["presented"]:
                differences.append("apresentado_em")
            status = "divergente" if differences else "conciliado"
        elif court:
            status = "somente_tribunal"
        elif internal:
            status = "somente_hub"
        else:
            status = "somente_apresentacoes"
        if presentation and internal:
            presentation_status = "coincide" if presentation == internal["presented"] else "divergente"
        elif presentation:
            presentation_status = "somente_apresentacoes"
        elif internal:
            presentation_status = "somente_hub"
        else:
            presentation_status = "sem_data"
        reconciliation.append({
            "numero_processo": process,
            "status": status,
            "divergencias": ";".join(differences),
            "ente_tribunal": court["name"] if court else "",
            "ente_hub": internal["name"] if internal else "",
            "valor_face_tribunal": f"{court['amount']:.2f}" if court else "",
            "valor_face_hub": f"{internal['amount']:.2f}" if internal else "",
            "apresentado_em_apresentacoes": presentation.isoformat() if presentation else "",
            "apresentado_em_hub": internal["presented"].isoformat() if internal else "",
            "status_data_apresentacao": presentation_status,
            "linha_tribunal": court["line"] if court else "",
            "linha_hub": internal["line"] if internal else "",
        })
        if court:
            hub_date = internal["presented"] if internal else None
            date_conflict = bool(presentation and hub_date and presentation != hub_date)
            selected_date = None if date_conflict else (presentation or hub_date)
            date_source = ("apresentacoes.json+hub.csv" if presentation and hub_date
                           else "apresentacoes.json" if presentation
                           else "hub.csv" if hub_date else "")
            clean_master.append({
                "numero_processo": process,
                "ente_devedor": court["name"],
                "valor_face": f"{court['amount']:.2f}",
                "apresentado_em": selected_date.isoformat() if selected_date else "",
                "fonte_data_apresentacao": date_source,
                "prazo_calculado": payment_deadline(selected_date).isoformat() if selected_date else "",
                "prazo_informado_hub": internal["reported_deadline"].isoformat() if internal else "",
                "status_conciliacao": status,
                "divergencias": ";".join(differences),
            })

    try:
        events = json.loads(payments_path.read_text(encoding="utf-8-sig"), parse_float=Decimal, parse_int=Decimal)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise DataError(f"pagamentos.json inválido: {exc}") from exc
    if not isinstance(events, list):
        raise DataError("pagamentos.json deve conter uma lista")

    parsed: list[Payment] = []
    rejected: list[dict[str, Any]] = []
    for index, raw in enumerate(events, start=1):
        try:
            parsed.append(parse_payment(raw, index))
        except DataError as exc:
            rejected.append({"registro": index, "evento_id": raw.get("evento_id", "") if isinstance(raw, dict) else "",
                             "processo_original": raw.get("processo", "") if isinstance(raw, dict) else "",
                             "motivo": str(exc), "registro_original": json.dumps(raw, ensure_ascii=False, default=str)})

    by_id: dict[str, list[Payment]] = defaultdict(list)
    for payment in parsed:
        by_id[payment.event_id].append(payment)
    accepted: list[Payment] = []
    audit: list[dict[str, Any]] = []
    for event_id, versions in sorted(by_id.items()):
        processes = {version.process for version in versions}
        if len(processes) != 1:
            for version in versions:
                rejected.append({"registro": version.source_index, "evento_id": event_id,
                                 "processo_original": version.process, "motivo": "evento_id repetido em processos diferentes; colisão ambígua",
                                 "registro_original": version.source_json})
            continue
        newest_time = max(version.updated_at for version in versions)
        newest = [version for version in versions if version.updated_at == newest_time]
        identities = {version.identity() for version in newest}
        if len(identities) != 1:
            for version in versions:
                rejected.append({"registro": version.source_index, "evento_id": event_id,
                                 "processo_original": version.process, "motivo": "versões conflitantes com o mesmo atualizado_em",
                                 "registro_original": version.source_json})
            continue
        chosen = newest[0]
        accepted.append(chosen)
        for version in versions:
            if version is chosen:
                continue
            action = "duplicata_exata" if version.identity() == chosen.identity() and version.updated_at == chosen.updated_at else "versao_substituida"
            audit.append({"registro": version.source_index, "evento_id": event_id, "acao": action,
                          "escolhido_registro": chosen.source_index, "processo": version.process,
                          "valor": f"{version.amount:.2f}", "atualizado_em": version.updated_at.isoformat()})

    clean_payments: list[dict[str, Any]] = []
    for payment in sorted(accepted, key=lambda item: (item.paid_on, item.event_id)):
        clean_payments.append({
            "evento_id": payment.event_id,
            "numero_processo": payment.process,
            "valor": f"{payment.amount:.2f}",
            "tipo": payment.kind,
            "valor_liquido": f"{payment.signed_amount:.2f}",
            "data_pagamento": payment.paid_on.isoformat(),
            "atualizado_em": payment.updated_at.isoformat(),
            "status_conciliacao": "processo_ausente_no_cadastro_tribunal" if payment.process not in master else "processo_presente_no_tribunal",
            "registro_origem": payment.source_index,
        })

    output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(output_dir / "precatorios_limpos.csv", clean_master,
              ["numero_processo", "ente_devedor", "valor_face", "apresentado_em", "fonte_data_apresentacao",
               "prazo_calculado", "prazo_informado_hub", "status_conciliacao", "divergencias"])
    write_csv(output_dir / "pagamentos_limpos.csv", clean_payments,
              ["evento_id", "numero_processo", "valor", "tipo", "valor_liquido", "data_pagamento", "atualizado_em",
               "status_conciliacao", "registro_origem"])
    write_csv(output_dir / "conciliacao_hub_tribunal.csv", reconciliation,
              ["numero_processo", "status", "divergencias", "ente_tribunal", "ente_hub", "valor_face_tribunal",
               "valor_face_hub", "apresentado_em_apresentacoes", "apresentado_em_hub",
               "status_data_apresentacao", "linha_tribunal", "linha_hub"])
    write_csv(output_dir / "pagamentos_rejeitados.csv", rejected,
              ["registro", "evento_id", "processo_original", "motivo", "registro_original"])
    write_csv(output_dir / "eventos_duplicados_ou_substituidos.csv", audit,
              ["registro", "evento_id", "acao", "escolhido_registro", "processo", "valor", "atualizado_em"])

    summary = {
        "arquivos": {"tribunal.csv": {"encoding": tribunal_encoding, "delimitador": tribunal_delimiter},
                     "hub.csv": {"encoding": "utf-8-sig", "delimitador": ","},
                     "apresentacoes.json": {"encoding": "utf-8-sig"}},
        "registros": {"tribunal_lidos": len(tribunal), "precatorios_validos": len(clean_master),
                      "hub_lidos": len(hub), "apresentacoes_lidas": len(presentation_rows),
                      "pagamentos_lidos": len(events), "pagamentos_validos": len(clean_payments),
                      "pagamentos_rejeitados": len(rejected), "eventos_auditados_como_duplicados_ou_substituidos": len(audit),
                      "conciliacoes_divergentes_ou_incompletas": sum(row["status"] != "conciliado" for row in reconciliation)},
        "problemas_de_estrutura": {"tribunal": tribunal_issues, "hub": hub_issues,
                                   "apresentacoes": presentation_issues},
        "decisoes": [
            "Cadastro de precatórios usa tribunal.csv como referência de registros e valores; divergências ficam visíveis, sem sobrescrever fonte.",
            "Datas vêm de apresentacoes.json quando coincidem com o hub; se só uma fonte tiver data, ela é usada; conflito não é resolvido automaticamente.",
            "Número CNJ é normalizado somente quando contém exatamente 20 dígitos.",
            "A versão válida mais recente de um evento vence pelo atualizado_em; empates conflitantes vão para rejeitados.",
            "Estorno permanece com valor positivo e tem valor_liquido negativo, sem alterar o registro bruto.",
            "Datas civis de timestamps preservam o dia escrito no offset original; confirmar regra de fuso com as partes.",
            "Eventos válidos sem processo no cadastro continuam no arquivo de pagamentos com status de conciliação pendente.",
        ],
    }
    (output_dir / "relatorio_execucao.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Limpa e concilia os arquivos do case BZR Group.")
    parser.add_argument("--input-dir", type=Path, default=Path("dados/originais/case-candidato/dados"))
    parser.add_argument("--output-dir", type=Path, default=Path("saida"))
    args = parser.parse_args()
    result = clean(args.input_dir, args.output_dir)
    print(json.dumps(result["registros"], ensure_ascii=False, indent=2))
    print(f"Arquivos gerados em: {args.output_dir}")


if __name__ == "__main__":
    main()
