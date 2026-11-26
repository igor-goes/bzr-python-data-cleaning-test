# Recomendação de migração (PostgreSQL)
# Revisar e validar no ambiente real. SQL NÃO foi executado.
# O exemplo espera que numero_processo legado tenha 20 dígitos sem pontuação.
# A unicidade global de evento_id depende da garantia do contrato.

BEGIN;

-- Falha antes de alterar dados se houver processo não recuperável ou evento duplicado.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM precatorio
        WHERE BTRIM(numero_processo) !~ '^[0-9]{20}$'
    ) THEN
        RAISE EXCEPTION 'Há numero_processo legado fora dos 20 dígitos; revisar/tratar antes da migração';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pagamento GROUP BY evento_id HAVING COUNT(*) > 1
    ) THEN
        RAISE EXCEPTION 'Há evento_id duplicado; reconciliar eventos antes da constraint única';
    END IF;
END $$;

-- Converte o CNJ legado de 20 dígitos para o padrão canônico de 25 caracteres.
ALTER TABLE precatorio
    ALTER COLUMN numero_processo TYPE VARCHAR(25)
    USING (
        SUBSTRING(BTRIM(numero_processo) FROM 1 FOR 7) || '-' ||
        SUBSTRING(BTRIM(numero_processo) FROM 8 FOR 2) || '.' ||
        SUBSTRING(BTRIM(numero_processo) FROM 10 FOR 4) || '.' ||
        SUBSTRING(BTRIM(numero_processo) FROM 14 FOR 1) || '.' ||
        SUBSTRING(BTRIM(numero_processo) FROM 15 FOR 2) || '.' ||
        SUBSTRING(BTRIM(numero_processo) FROM 17 FOR 4)
    );

ALTER TABLE precatorio
    ADD CONSTRAINT precatorio_numero_processo_formato_chk
    CHECK (numero_processo ~ '^[0-9]{7}-[0-9]{2}\.[0-9]{4}\.[0-9]\.[0-9]{2}\.[0-9]{4}$');

-- Confirmar com o tribunal que evento_id é globalmente único antes de aplicar.
ALTER TABLE pagamento
    ADD CONSTRAINT pagamento_evento_id_uk UNIQUE (evento_id);

-- Eventos existentes não têm atualizado_em no schema antigo. -infinity permite
-- que uma versão recebida com timestamp válido os atualize; remover o default
-- impede novos registros sem timestamp de origem.
ALTER TABLE pagamento
    ADD COLUMN origem_atualizado_em TIMESTAMPTZ NOT NULL DEFAULT '-infinity'::timestamptz;
ALTER TABLE pagamento
    ALTER COLUMN origem_atualizado_em DROP DEFAULT;

CREATE TABLE pagamento_evento_versao (
    evento_id       TEXT          NOT NULL,
    atualizado_em   TIMESTAMPTZ   NOT NULL,
    precatorio_id   BIGINT        NOT NULL REFERENCES precatorio (id),
    tipo            TEXT          NOT NULL CHECK (tipo IN ('pagamento', 'estorno')),
    valor           NUMERIC(15,2) NOT NULL CHECK (valor > 0),
    pago_em         DATE          NOT NULL,
    payload_sha256  CHAR(64)      NOT NULL,
    payload_bruto   JSONB         NOT NULL,
    recebido_em     TIMESTAMPTZ   NOT NULL DEFAULT now(),
    PRIMARY KEY (evento_id, atualizado_em)
);

CREATE TABLE importacao_lote (
    id              BIGSERIAL PRIMARY KEY,
    nome_arquivo    TEXT          NOT NULL,
    sha256          CHAR(64)      NOT NULL,
    recebido_em     TIMESTAMPTZ   NOT NULL DEFAULT now(),
    status          TEXT          NOT NULL CHECK (status IN ('recebido', 'validado', 'concluido', 'rejeitado')),
    registros_lidos INTEGER       NOT NULL DEFAULT 0,
    registros_ok    INTEGER       NOT NULL DEFAULT 0,
    registros_erro  INTEGER       NOT NULL DEFAULT 0,
    UNIQUE (nome_arquivo, sha256)
);

COMMIT;

-- Upsert sugerido para pagamento corrente:
-- ON CONFLICT (evento_id) DO UPDATE SET ...
-- WHERE EXCLUDED.origem_atualizado_em > pagamento.origem_atualizado_em;
-- Versões recebidas são guardadas em pagamento_evento_versao antes do upsert.
