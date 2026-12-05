# VADE MECUM BRASIL

Base de legislação do escritório, atualizada automaticamente todos os dias a partir das compilações oficiais (Planalto, CNJ, OAB, ALESC, TJSC, Prefeitura de Joinville), para consulta e conferência de texto literal.

> As leis não são protegidas por direito autoral (Lei nº 9.610/1998, art. 8º, IV).
> Esta base é cópia para consulta: o texto oficial continua sendo o publicado no Diário Oficial.

## Onde está cada coisa

| Caminho | O que é |
|---|---|
| [`STATUS.md`](STATUS.md) | Lista das normas, situação da última coleta e data da última alteração |
| [`ALTERACOES.md`](ALTERACOES.md) | Registro diário das mudanças detectadas, com os artigos alterados |
| `federal/<norma>/texto.md` | Redação vigente (sem os trechos tachados) |
| `federal/<norma>/texto-com-revogados.md` | Texto integral, com os trechos revogados entre `~~ ~~` |
| `federal/<norma>/original.html` | Página oficial exatamente como foi baixada |
| [`catalogo.yml`](catalogo.yml) | Lista das normas acompanhadas e seus endereços oficiais |
| [`PENDENTES.md`](PENDENTES.md) | Normas aprovadas que ainda não entram na coleta automática, e por quê |
| `scripts/atualizar.py` | Programa que baixa, converte e registra as mudanças |

Outras pastas: `oab/` (Regulamento Geral e Código de Ética, PDF consolidado do Conselho Federal), `cnj/` (Provimento 149/2023 — Código Nacional de Normas do Foro Extrajudicial), `sc/` (Constituição e leis estaduais pela ALESC; Códigos de Normas do TJSC) e `joinville/` (legislação urbanística consolidada pela Prefeitura). Nas normas vindas de PDF há `original.pdf` no lugar de `original.html` e não há `texto-com-revogados.md`.

## Redação anterior

Cada mudança no texto fica gravada no histórico do Git com a data. Para ver a redação vigente numa data passada, abra o arquivo `texto.md` da norma no GitHub e clique em **History**.

## Incluir uma norma

Acrescente um bloco no `catalogo.yml` com `id`, `esfera`, `titulo` e o endereço oficial em `fontes`. A coleta roda sozinha assim que o arquivo é salvo.

## Rodar a atualização na hora

Aba **Actions** → **Atualizar legislação** → **Run workflow**.
