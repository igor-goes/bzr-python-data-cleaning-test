# Recomendação de migração (PostgreSQL)
# Revisar no ambiente real. SQL NÃO executado.
# A unicidade global de evento_id depende de confirmação do contrato.

BEGIN;

-- CNJ formatado tem 25 caracteres; CHAR(20) é insuficiente.
ALTER TABLE precatorio
    ALTER COLUMN numero_processo TYPE VARCHAR(25)
    USING BTRIM(numero_processo)::VARCHAR(25);

ALTER TABLE precatorio
    ADD CONSTRAINT precatorio_numero_processo_formato_chk
    CHECK (numero_processo ~ '^[0-9]{7}-[0-9]{2}\.[0-9]{4}\.[0-9]\.[0-9]{2}\.[0-9]{4}$');

-- Esta constraint falhará se houver duplicatas existentes; consultar antes.
ALTER TABLE pagamento
    ADD CONSTRAINT pagamento_evento_id_uk UNIQUE (evento_id);

ALTER TABLE pagamento
    ADD COLUMN origem_atualizado_em TIMESTAMPTZ;

-- Histórico de versões para que upsert não apague a evidência da revisão.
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

-- Ingestão proposta: salvar versões em auditoria; atualizar estado corrente
-- com ON CONFLICT (evento_id) DO UPDATE somente se a versão recebida for mais
-- recente; gravar lote e eventos na mesma transação; publicar só após revisão.
-- Pré-checagem:
-- SELECT evento_id, COUNT(*) FROM pagamento GROUP BY evento_id HAVING COUNT(*) > 1;
