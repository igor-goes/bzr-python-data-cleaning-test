# Diagnóstico e plano de prevenção — case BZR Group

## Escopo e método

Analisei os arquivos recebidos sem alterar os bytes de entrada. A cópia do ZIP e sua extração literal estão em dados/originais/; os resultados reproduzíveis ficam em saida/. O programa usa tribunal.csv como referência da lista e do valor de face, conforme o fluxo descrito, mas conserva diferenças na conciliação. Essa escolha precisa ser validada com a operação antes de produção.

Os números dos eventos são a posição 1-based na lista JSON, junto do evento_id, pois o arquivo usa múltiplas linhas por registro. Linhas dos CSVs contam o cabeçalho como linha 1.

## Diagnóstico priorizado

### 1. Reprocessamento pode duplicar pagamentos — crítico

- Evidência: pagamentos.json, eventos 2 e 4 (ev-002) são cópias idênticas. Eventos 1 e 9 (ev-001) têm o mesmo identificador e processo, mas valores 15.000,00 e 15.500,00; o segundo tem atualizado_em posterior. O fluxo diz que uma falha leva o operador a rodar o arquivo de novo e somar valores. Em schema.sql, pagamento.evento_id não tem unicidade.
- Impacto: reexecuções podem aumentar o total pago sem novo desembolso; uma correção pode ser somada como novo pagamento.
- Causa: importação sem idempotência e banco sem chave de origem única. A repetição exata revela o risco; a versão mais recente de ev-001 parece uma revisão, hipótese a confirmar.
- Tratamento: uma cópia de ev-002 é mantida; para ev-001, a versão mais recente vence e a anterior fica auditada.

### 2. Estorno pode aumentar o total pago — crítico

- Evidência: pagamentos.json, evento 8 (ev-007), tem tipo estorno e valor positivo de 5.000. schema.sql permite estorno, mas o leiaute diz que tipo é sempre pagamento. O fluxo fala em somar cada valor.
- Impacto: somar sem considerar o tipo adiciona 5.000 em vez de abater a saída anterior. Nesta amostra, ev-006 paga 5.000 e ev-007 estorna 5.000; líquido calculado é zero.
- Causa: contrato, consumidor e regra de sinal não estão alinhados.
- Tratamento: valor original continua positivo e valor_liquido fica negativo no estorno. Confirmar a regra antes de produção.

### 3. Eventos inválidos são descartados sem aviso — alto

- Evidência: o enunciado diz que eventos não importáveis são ignorados sem aviso. pagamentos.json: evento 5 (ev-004) tem valor null; evento 11 (ev-009) tem -200 com tipo pagamento; evento 12 (ev-010) não tem processo.
- Impacto: totais ficam incompletos sem a operação saber que precisa corrigir ou investigar.
- Causa: o silêncio é uma falha de processo descrita no enunciado.
- Tratamento: os três registros estão em pagamentos_rejeitados.csv, com motivo e conteúdo original.

### 4. Prazo de pagamento no hub está errado — alto

- Evidência: hub.csv, linha 2, processo 0012345-10.2019.8.26.0053, apresentado em 2025-04-02, tem prazo 2027-12-31. Pela regra, apresentação até 2 de abril vence em 31 de dezembro do ano seguinte: 2026-12-31.
- Impacto: a carteira pode mostrar prazo um ano mais tarde e prejudicar a priorização.
- Causa provável: cálculo ou digitação incorretos na exportação do hub; a amostra não distingue.
- Tratamento: prazo recalculado e divergência registrada.

### 5. Layout e codificação do CSV do tribunal contradizem a documentação — alto

- Evidência: DOCUMENTACAO_TRIBUNAL.md diz CSV UTF-8 separado por vírgulas e valores com ponto decimal. dados/tribunal.csv usa ponto e vírgula, valores como 45.000,00 e bytes Windows-1252.
- Impacto: leitor UTF-8 pode falhar ou corromper nomes; leitor de vírgula pode quebrar campos e valores.
- Causa: contrato publicado não descreve o arquivo entregue.
- Tratamento: separador detectado, Windows-1252 usado quando UTF-8 estrito falha e decimal brasileiro convertido; original intacto.

### 6. Valor de face diverge entre fontes — alto

- Evidência: processo 0023456-21.2020.8.26.0053, tribunal.csv linha 3: 30.000,00; hub.csv linha 3: 31.000,00.
- Impacto: saldo devedor pode estar superestimado em 1.000,00.
- Causa: origem não demonstrada; atualização defasada, erro de carga ou erro de fonte são possíveis.
- Tratamento: tribunal fica na base limpa; nenhuma fonte é sobrescrita.

### 7. Ente devedor diverge para o mesmo processo — alto

- Evidência: processo 0045678-43.2021.5.02.0011, tribunal.csv linha 5 identifica União; hub.csv linha 5 identifica Município de Santos. Valores coincidem em 9.800,00.
- Impacto: passivo pode ser atribuído ao ente errado.
- Causa: não identificável com os arquivos.
- Tratamento: cadastro resultante conserva o valor do tribunal e sinaliza divergência; isso não confirma que o dado operacional esteja resolvido.

### 8. Comparação literal não tolera variações de representação — médio

- Evidência: hub.csv linha 3 escreve o processo 2 sem pontuação; tribunal.csv linha 3 usa o padrão CNJ. Ente no hub está sem acentos e em caixa alta.
- Impacto: comparação por texto exato pode criar falsos desencontros.
- Causa: falta chave canônica e regra de normalização.
- Tratamento: processo só é normalizado com exatamente 20 dígitos; nomes são normalizados somente para comparação, preservando a grafia original.

### 9. Os conjuntos de processos não coincidem — médio

- Evidência: hub.csv linha 6 contém 0056789-54.2017.4.03.6100, ausente do tribunal.csv. tribunal.csv linha 6 contém 0067890-65.2016.8.26.0053, ausente do hub. pagamentos.json evento 13 (ev-011) tem pagamento válido de 4.000 para 0067890.
- Impacto: não há visão única para saber se falta cadastro, atualização ou associação do pagamento.
- Causa: incompletude entre arquivos; a amostra não prova qual lado está defasado.
- Tratamento: base cadastral parte dos cinco registros do tribunal; conciliação conserva os dois casos. Pagamento válido não é apagado por falta de cadastro, mas recebe estado de conciliação.

### 10. As datas de apresentação também estão em um arquivo não documentado — médio/alto

- Evidência: o pacote contém dados/apresentacoes.json com seis processos, mas DOCUMENTACAO_TRIBUNAL.md descreve somente pagamentos.json e tribunal.csv. As datas civis dos cinco primeiros processos coincidem com hub.csv. O sexto, 0067890-65.2016.8.26.0053, consta no tribunal.csv linha 6 e em apresentacoes.json como 2023-12-31, mas não tem linha no hub.
- Impacto: ignorar esse arquivo deixa sem data e sem prazo um precatório que tem data disponível. Pela regra do enunciado, 2023-12-31 gera prazo 2025-12-31.
- Causa: formato, finalidade e autoridade de apresentacoes.json não foram documentados.
- Tratamento nesta entrega: leio as seis entradas, comparo com as datas do hub e uso a data quando as fontes coincidem ou quando só uma fornece data. Se houver conflito, não escolho automaticamente e deixo a data/prazo calculado em branco.

### 11. Valores e datas de pagamentos não seguem o leiaute — médio

- Evidência: pagamentos.json evento 2 (ev-002) traz valor como texto "2.500,50" e data "10/04/2025"; a documentação pede número decimal com ponto e data ISO.
- Impacto: parser estrito pode rejeitar evento válido; parser ambíguo pode trocar decimais ou dia/mês.
- Tratamento: valor interpretado como 2.500,50 e data como dia/mês/ano; transformação auditável.

### 12. O banco limita o tamanho do processo CNJ — médio/alto

- Evidência: schema.sql define numero_processo CHAR(20), mas o padrão formatado nos dados tem 25 caracteres.
- Impacto: inserção pode falhar ou truncar identificadores, comprometendo unicidade.
- Causa: tamanho da coluna não corresponde ao dado usado.

### 13. O fuso no corte de prazo precisa de regra explícita — médio

- Evidência: hub.csv linha 5 tem apresentado_em 2025-04-02T23:30:00-03:00; em UTC já é 3 de abril. O prazo mostrado é 2026-12-31. O contrato não define fuso.
- Impacto: converter ou preservar o dia civil pode mudar o prazo por um ano.
- Tratamento: preservo o dia escrito com offset, coerente com o prazo desta linha; confirmar antes de produção.

## Saídas

- saida/precatorios_limpos.csv: cinco registros do tribunal, processo canônico, valores convertidos e prazos recalculados usando apresentacoes.json e hub.csv; conflitos de data ficam sem resolução automática.
- saida/pagamentos_limpos.csv: oito eventos válidos depois de resolver duplicata/revisão; inclui líquido e estado de conciliação.
- saida/conciliacao_hub_tribunal.csv: divergências e ausências sem descartar evidência.
- saida/pagamentos_rejeitados.csv: três eventos não importáveis com motivo e JSON original.
- saida/eventos_duplicados_ou_substituidos.csv: duplicata de ev-002 e versão anterior de ev-001.
- saida/relatorio_execucao.json: contagens, layout e decisões aplicadas.

## Prevenção

### Processo operacional

1. Receber cada arquivo em pasta imutável por lote; guardar SHA-256, data de recebimento e remetente. Documentar também apresentacoes.json.
2. Validar cabeçalho, encoding, delimitador, colunas, datas, valores e volume antes de importar. Falha estrutural deve parar o lote e avisar.
3. Importar em staging; gerar aceitos, rejeitados e divergências. Exigir correção ou decisão humana para rejeitados e conflitos materiais.
4. Conciliar por CNJ canônico e Decimal; criar fila de exceções em vez de abrir e salvar CSV no Excel.
5. Publicar a carteira somente após transação e conciliação aprovadas; guardar entradas e saídas por lote.

### Script de importação

- Usar Decimal, validação explícita de esquema e regras por tipo.
- Ser idempotente: mesma versão não altera saldo; atualização mais recente substitui estado corrente conforme atualizado_em e mantém trilha.
- Processar lote em transação. Erro inesperado faz rollback; erro por linha vai para quarentena com motivo, contagem e alerta.
- Preservar valor bruto de estorno, calcular sinal pela regra aprovada e testar pagamento/estorno em conjunto.
- Validar CNJ e dígito verificador quando regra e fonte oficial forem confirmadas.
- Manter relatório por evento e reconciliação antes/depois; bloquear publicação acima da tolerância aprovada.

### Banco de dados

Proposta em sql/recomendacoes.sql. Ela converte o CNJ legado de 20 dígitos para a forma canônica de 25, mas aborta se encontrar registros fora do formato ou evento_id duplicado. A constraint evento_id pressupõe unicidade global conforme a documentação. SQL não foi executado em banco; validar a estratégia de migração e os dados existentes antes de aplicar.

## Perguntas antes de produção

1. tribunal.csv é a fonte oficial para ente e valor de face? Quem decide divergências com o hub?
2. ev-001 é revisão do mesmo evento? atualizado_em determina precedência ou são pagamentos distintos?
3. evento_id é globalmente único entre processos e lotes? Pode ser reutilizado?
4. Estorno chega com valor positivo e deve reduzir o líquido? Pode ser parcial?
5. Qual fuso vale para a data de apresentação no corte de 2 de abril?
6. Tribunal pode enviar sempre UTF-8, CSV com contrato fixo, decimal ponto e data ISO?
7. Como tratar pagamento de processo ausente do cadastro semanal: importar pendente, bloquear ou solicitar cadastro?
8. ev-009 é erro de sinal ou deveria ser estorno? Qual fluxo de correção?
9. Há histórico de processos, ente e valor de face, e regra para mudanças?
10. Qual retenção e controle de acesso se aplicam aos arquivos brutos e dados financeiros?
11. Como tratar eventos duplicados que já existem no banco antes da unicidade?
12. Qual tolerância de conciliação é aceita e quem aprova a publicação?
13. Qual arquivo é autoridade para apresentado_em: apresentacoes.json ou hub.csv? Como resolver divergência?
