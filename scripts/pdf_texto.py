"""
Conversão de PDF (com texto, não digitalizado) em texto corrido, um
dispositivo por parágrafo, no mesmo formato dos textos vindos de HTML.

Usado para normas que só existem em PDF consolidado (OAB, TJSC).

Regras, todas baseadas na geometria e no tamanho das letras:
- corpo do texto: o tamanho de letra mais frequente do documento;
- chamada de nota (número sobrescrito, letra bem menor): vira "[n]";
- nota de rodapé: linha que começa por chamada sobrescrita e as que a
  seguem em letra menor; vão para a seção "Notas da edição oficial";
- cabeçalho/rodapé de página: linhas que se repetem em muitas páginas e
  números de página isolados; são descartados;
- parágrafo novo: início de dispositivo (Art., §, inciso, alínea, título),
  espaço vertical maior que o normal, ou linha anterior terminada antes da
  margem direita com pontuação final.
"""

from __future__ import annotations

import collections
import io
import re

import pymupdf

INICIO_DISPOSITIVO = re.compile(
    r"^(Art\.?\s*\d|Artigo\s+\d|§\s*\d|Parágrafo único|[IVXLCDM]+\s*[-–—]"
    r"|[a-z]\)\s|\d+\)\s"
    # Títulos só com numeração ("Subseção II"), para não confundir com
    # "Subseção, quando..." no meio de uma frase que mudou de linha.
    r"|(?:LIVRO|T[ÍI]TULO|CAP[ÍI]TULO|SE[ÇC][ÃA]O|SUBSE[ÇC][ÃA]O|Livro|Título|Capítulo|Seção|Subseção)"
    r"\s+(?:[IVXLCDM]+|ÚNIC[OA]|Únic[oa]|PRELIMINAR|Preliminar)\b"
    r"|PARTE\s+(?:GERAL|ESPECIAL|[IVXLCDM]+)\b|ANEXO\b"
    r"|\(reda[çc][ãa]o|\(revogad|\(inclu[íi]d|\(acrescid)"
)
FIM_DE_FRASE = re.compile(r"[.;:!?)]\s*(\[\d+\])*$")
DISPOSITIVO_NO_MEIO = re.compile(
    r"(?<=[;.:)])\s+(?=Art\.?\s?\d+[\d.]*\s*[º°o]?\.?\s+[A-ZÁÉÍÓÚÂÊÔÃÕÇ]"
    r"|[IVXLCDM]+\s?[–—-]\s[a-zà-ú]"
    r"|§\s?\d+[º°o]?\s+[A-ZÁÉÍÓÚÂÊÔÃÕÇ])"
)


def _linhas(pagina, corpo: float):
    """Linhas da página (PyMuPDF), de cima para baixo, com texto, posição,
    tamanho dominante e chamadas de nota marcadas como [n]. Linha em branco
    vira {"vazio": True} (separa parágrafos em vários PDFs).

    O PyMuPDF decide os espaços entre palavras pela largura do caractere de
    espaço de cada fonte, como o pdftotext; medir a distância entre letras
    falha em linhas justificadas comprimidas (ex.: Código de Normas do TJSC).
    """
    brutas = []
    for bloco in pagina.get_text("dict")["blocks"]:
        if bloco.get("type") != 0:
            continue
        for linha in bloco["lines"]:
            spans = [s for s in linha["spans"]]
            if not spans:
                continue
            x0, y0, x1, y1 = linha["bbox"]
            if not re.sub("[\u200b\u200c\u200d\ufeff]", "", "".join(s["text"] for s in spans)).strip():
                brutas.append({"vazio": True, "top": y0})
                continue
            brutas.append({"spans": spans, "x0": x0, "x1": x1, "top": y0, "bottom": y1})

    # Junta pedaços da mesma linha visual (mesma altura), da esquerda p/ direita
    brutas.sort(key=lambda l: (round(l["top"]), l.get("x0", 0)))
    visuais: list[dict] = []
    for l in brutas:
        if l.get("vazio"):
            visuais.append(l)
            continue
        ultima = next((v for v in reversed(visuais) if not v.get("vazio")), None)
        if ultima and abs(ultima["top"] - l["top"]) < 2.5 and l["x0"] >= ultima["x1"] - 1:
            # Pedaços separados por distância visível são palavras diferentes
            # (alguns PDFs gravam cada palavra como uma "linha" própria).
            if l["x0"] - ultima["x1"] > 1.0:
                ultima["spans"].append(dict(l["spans"][0], text=" ", flags=0))
            ultima["spans"] += l["spans"]
            ultima["x1"] = max(ultima["x1"], l["x1"])
        else:
            visuais.append(dict(l))

    saida = []
    for l in visuais:
        if l.get("vazio"):
            saida.append(l)
            continue
        normais = [s for s in l["spans"] if re.sub("[\u200b\ufeff]", "", s["text"]).strip()]
        tamanhos = collections.Counter()
        for s in normais:
            tamanhos[round(s["size"], 1)] += len(s["text"].strip())
        dominante = tamanhos.most_common(1)[0][0] if tamanhos else corpo
        texto = ""
        primeira_sobrescrita = False
        for s in l["spans"]:
            # Espaços invisíveis (U+200B) dos PDFs da Prefeitura de Joinville:
            # dois seguidos fazem as vezes de espaço entre palavras
            # ("potencial​​de"); um só separa pedaços da mesma
            # expressão ("476​/2017") e é removido.
            t = re.sub("[​‌‍﻿]{2,}", " ", s["text"])
            t = re.sub("[​‌‍﻿]", "", t)
            sobrescrito = t.strip() and (s["size"] < dominante * 0.72 or (s["flags"] & 1)) \
                and re.fullmatch(r"\d{1,4}", t.strip())
            if sobrescrito:
                if not texto.strip():
                    primeira_sobrescrita = True
                texto = texto.rstrip() + f"[{t.strip()}]" + (" " if t.endswith(" ") else "")
            else:
                texto += t
        texto = re.sub(r"\s+", " ", texto).strip()
        if not texto:
            continue
        saida.append({
            "texto": texto, "x0": l["x0"], "x1": l["x1"], "top": l["top"], "bottom": l["bottom"],
            "tamanho": dominante,
            "nota": primeira_sobrescrita and dominante < corpo - 0.5,
        })
    return saida


def pdf_para_texto(conteudo: bytes) -> tuple[str, list[str]]:
    """Devolve (texto do corpo, notas de rodapé)."""
    doc = pymupdf.open(stream=conteudo, filetype="pdf")
    paginas = list(doc)

    tamanhos = collections.Counter()
    for p in paginas:
        for b in p.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                for sp in l["spans"]:
                    tamanhos[round(sp["size"], 1)] += len(sp["text"].strip())
    corpo = tamanhos.most_common(1)[0][0]

    todas_brutas = [_linhas(p, corpo) for p in paginas]
    todas = [[l for l in ls if not l.get("vazio")] for ls in todas_brutas]

    # Cabeçalhos/rodapés repetidos: mesmo texto (sem dígitos) em ≥ 30% das páginas
    contagem = collections.Counter()
    for linhas in todas:
        vistos = {re.sub(r"\d+", "#", l["texto"]) for l in linhas[:3] + linhas[-3:]}
        contagem.update(vistos)
    limite = max(3, int(len(paginas) * 0.3))
    repetidos = {t for t, n in contagem.items() if n >= limite}

    # Margens do corpo (mais frequentes)
    corpo_linhas = [l for ls in todas for l in ls if not l["nota"]]
    margem_esq = collections.Counter(round(l["x0"]) for l in corpo_linhas).most_common(1)[0][0]
    direitas = sorted(round(l["x1"]) for l in corpo_linhas)
    margem_dir = direitas[int(0.95 * len(direitas)) - 1]
    espacos = collections.Counter()
    for ls in todas:
        for a, b in zip(ls, ls[1:]):
            espacos[round(b["top"] - a["top"])] += 1
    entrelinha = espacos.most_common(1)[0][0] if espacos else corpo * 1.2

    paragrafos: list[str] = []
    notas: list[str] = []
    atual = ""
    anterior = None
    for num_pag, linhas in enumerate(todas_brutas):
        reais = [l for l in linhas if not l.get("vazio")]
        bordas = {id(l) for l in reais[:3] + reais[-3:]}
        em_nota = False
        quebra = False
        for l in linhas:
            if l.get("vazio"):
                quebra = True
                continue
            chave = re.sub(r"\d+", "#", l["texto"])
            if id(l) in bordas and (chave in repetidos or re.fullmatch(r"(Página\s*)?\d{1,4}(\s*(de|/)\s*\d+)?", l["texto"])):
                continue
            if l["nota"]:
                em_nota = True
                m = re.match(r"\[(\d+)\]\s*(.*)", l["texto"])
                notas.append(f"[{m.group(1)}] {m.group(2)}" if m else l["texto"])
                continue
            if em_nota and l["tamanho"] < corpo - 0.5:
                notas[-1] += " " + l["texto"]  # continuação da nota
                continue
            em_nota = False

            mesma_pagina = anterior is not None and anterior["pagina"] == num_pag
            novo = (
                anterior is None
                or (quebra and mesma_pagina)
                or INICIO_DISPOSITIVO.match(l["texto"])
                or (mesma_pagina and l["top"] - anterior["top"] > entrelinha * 1.5)
                or (FIM_DE_FRASE.search(atual) and anterior["x1"] < margem_dir - 40)
                or (l["x0"] - margem_esq > 60 and l["x1"] < margem_dir - 60)  # linha centralizada (título)
                or (anterior["x0"] - margem_esq > 60 and anterior["x1"] < margem_dir - 60)
            )
            quebra = False
            if novo and atual:
                paragrafos.append(atual)
                atual = l["texto"]
            elif atual.endswith("-") and not atual.endswith(" -"):
                atual += l["texto"]
            else:
                atual = (atual + " " + l["texto"]).strip()
            anterior = dict(l, pagina=num_pag)
    if atual:
        paragrafos.append(atual)

    finais = []
    for p in paragrafos:
        p = re.sub(r"\s+", " ", p).strip()
        # Dispositivo que o próprio PDF deixou na mesma linha do anterior
        # ("...acervo; II – esclarecer", "...interino) Art. 61. O banco"):
        # separa quando vem após pontuação e começa como dispositivo.
        for parte in DISPOSITIVO_NO_MEIO.split(p):
            # "Art 98." / "Art.15." (como no PDF do TJSC) → "Art. 98." / "Art. 15."
            parte = re.sub(r"^Art\s*\.?\s*(?=\d)", "Art. ", parte.strip())
            if parte:
                finais.append(parte)
    return "\n\n".join(finais) + "\n", notas
