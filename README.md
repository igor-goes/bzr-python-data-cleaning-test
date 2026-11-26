# BZR Group — teste técnico de limpeza de dados

Implementação em Python 3.10+ para diagnosticar e limpar o case sem alterar as entradas originais.

## Como executar

Na raiz do repositório:

    python src/limpar_dados.py
    python -m unittest discover -s tests -v

O programa lê tribunal.csv, hub.csv, apresentacoes.json e pagamentos.json em dados/originais/case-candidato/dados/, e escreve CSVs e resumo em saida/. Para outras pastas:

    python src/limpar_dados.py --input-dir caminho/para/dados --output-dir caminho/para/saida

Usa apenas a biblioteca padrão do Python. dados/originais/case-candidato.zip preserva o pacote recebido; a pasta ao lado é sua extração literal. Os hashes do ZIP e dos arquivos extraídos estão em dados/originais/SHA256SUMS.txt. Não edite essas entradas. Arquivos em saida/ podem ser recriados executando o script.

## Entrega

- DIAGNOSTICO.md: evidências, impactos, causas, prevenção e perguntas pendentes.
- src/limpar_dados.py: validação, normalização conservadora, conciliação e quarentena.
- tests/test_regras.py: testes das regras de maior risco.
- sql/recomendacoes.sql: proposta PostgreSQL, não executada.
- saida/: base limpa, conciliação e relatórios gerados.

## Uso de IA

Usei IA como apoio para estruturar hipóteses, revisar regras e preparar código e testes. Conferi a saída contra registros do ZIP, comparei bytes e linhas dos arquivos originais, revisei decisões de conciliação e executei os testes automatizados. Decisões dependentes de confirmação do tribunal ou da operação estão destacadas em DIAGNOSTICO.md; o resultado é uma análise do case, não uma aprovação para produção.
