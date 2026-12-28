# Instruções para o Claude — VADE MECUM

Este repositório é a base de legislação do escritório do Dr. Karlo Murillo (advogado, OAB/SC). Serve para o Claude ler e citar o **texto literal** das normas.

## Como consultar

- Comece por `STATUS.md`: diz quais normas existem, em que pasta e se a última coleta deu certo.
- Texto vigente: `<esfera>/<id>/texto.md`. Procure o artigo com `grep -nE "^Art(\.|igo) 51([^0-9]|$)" federal/lei-8245-1991/texto.md` (o padrão serve para "Art. 51º", "51.", "51-A", "1.º", "Artigo 51" e, com ponto de milhar, `"^Art(\.|igo) 1\.051([^0-9]|$)"`) e leia o trecho inteiro com o Read, incluindo parágrafos, incisos e alíneas até o artigo seguinte.
- Redação revogada ou anterior: `texto-com-revogados.md` (trechos tachados entre `~~ ~~`) e o histórico do Git (`git log -p -- <arquivo>`; o clone é raso, então busque mais histórico com `git fetch --depth=N` quando precisar de datas antigas).
- Busca temática em todas as normas: `grep -rn -i "garantia" --include=texto.md .`
- Pastas: `federal/` (Planalto), `oab/` (Regulamento Geral e Código de Ética), `cnj/` (Provimento 149/2023 — Código Nacional de Normas do Foro Extrajudicial), `sc/` (Constituição e leis do Estado, pela ALESC, e Códigos de Normas do TJSC), `joinville/` (legislação urbanística consolidada pela Prefeitura: Plano Diretor, LOT, EIV).
- Normas vindas de **PDF** (OAB, TJSC e Prefeitura de Joinville): não há `texto-com-revogados.md`. Na OAB, `[n]` no texto remete às "Notas da edição oficial" no fim do arquivo (resolução que alterou, incluiu ou revogou). No TJSC, as alterações aparecem no próprio texto, como "(redação alterada por meio do Provimento n. …)". A divisão em parágrafos é reconstruída do PDF: confira a página do `original.pdf` quando a formatação importar.

## Regras ao citar

- Transcreva o texto exatamente como está no arquivo, com a referência completa (artigo, parágrafo, inciso, alínea e norma).
- Se a norma ou o dispositivo não estiver na base, diga **NÃO ENCONTREI** na base e indique onde conferir. Nunca reconstrua o texto de memória.
- Se `STATUS.md` mostrar ERRO ou coleta antiga para a norma, avise que o texto pode estar desatualizado.
- Situação **REVOGADA** no `STATUS.md`: a norma foi revogada por inteiro; o `texto.md` traz o último texto só para consulta (fatos, contratos ou editais anteriores). Ao citar, diga que está revogada e por qual norma (a nota de revogação está no início do texto).
- **Lei Uniforme de Genebra** (`federal/decreto-57663-1966`): os Anexos são **transcrição conferida** do Diário Oficial (fonte só em imagem), marcada "OK (transcrição conferida)" no STATUS e não atualizada automaticamente. Anexo I (Lei Uniforme, arts. 1 a 78) e Anexo II (reservas, arts. 1 a 23) recomeçam a numeração: ao citar, diga de qual anexo é o artigo e lembre as reservas do Brasil (arts. 2, 3, 5, 6, 7, 9, 10, 13, 15, 16, 17, 19 e 20 do Anexo II).
- **Joinville — leis gerais** (`joinville-lei-organica`, `joinville-lc-84-2000` Posturas, `joinville-lei-1715-1979` Código Tributário, `joinville-lc-155-2003` ISSQN, `joinville-lc-266-2008` Estatuto dos Servidores): compilação **privada** do leis.org (LeisMunicipais), a que a Câmara remete; salvas à mão em 28/12/2026 e **não atualizadas automaticamente** (STATUS: "OK (compilação do leis.org salva à mão em 28/12/2026)"). Ao citar, diga que o texto vem dessa compilação e que o oficial é o do DOEM. A Lei Orgânica ainda **não inclui a Emenda nº 34/2026, que altera o art. 25, § 3º** — avise ao citar esse dispositivo.
- Normas aprovadas mas ainda fora da coleta estão em `PENDENTES.md`. Para elas, diga **NÃO ENCONTREI** na base.
- A base é cópia para consulta; o texto oficial é o da publicação oficial (Diário Oficial, DOE/SC, DOEM Joinville, DEOAB, DJe).

## Ampliação sob demanda (decisão de 05/12/2026)

A base é uma seleção, não toda a legislação. Ela cresce conforme os casos: quando um trabalho precisar de norma que não está no `STATUS.md`, diga **NÃO ENCONTREI** na base e ofereça incluí-la. Com a concordância do Dr. Karlo, acrescente o bloco no `catalogo.yml` (endereço oficial do Planalto ou do órgão), envie, acompanhe a coleta no GitHub Actions (`gh run watch`) e só então cite o texto, já a partir da base.

## Manutenção

- Normas novas entram pelo `catalogo.yml`; a coleta roda sozinha no GitHub Actions (duas vezes ao dia, 06:17 e 17:43 de Brasília, e a cada mudança no catálogo ou nos scripts).
- O ambiente do Claude não acessa os sites oficiais; quem baixa é o GitHub Actions. Para testar a conversão localmente: `python scripts/atualizar.py --arquivo pagina.html --id <id>`.
- Nunca coloque dados de clientes neste repositório: ele é público.
