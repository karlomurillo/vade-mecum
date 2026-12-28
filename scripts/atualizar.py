#!/usr/bin/env python3
"""
VADE MECUM do escritório — coleta e atualização das normas.

Para cada norma do catalogo.yml:
  1. baixa a página oficial (tenta as fontes na ordem);
  2. confere se a página é mesmo a norma (tamanho, artigos, número);
  3. gera dois textos:
       texto.md                 → redação vigente (trechos tachados removidos)
       texto-com-revogados.md   → tudo, com os trechos tachados entre ~~ ~~
  4. guarda a página original (original.html);
  5. se o texto vigente mudou, registra em ALTERACOES.md quais artigos mudaram.

No fim, atualiza STATUS.md (situação de cada norma e data da última coleta).

Uso:
  python scripts/atualizar.py                 # todas as normas
  python scripts/atualizar.py lei-8245-1991   # só as indicadas
  python scripts/atualizar.py --arquivo pagina.html --id lei-8245-1991
                                              # converte um HTML local (teste)
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import time
from urllib.parse import urljoin
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
import yaml
from bs4 import BeautifulSoup, Comment, NavigableString, Tag

RAIZ = Path(__file__).resolve().parent.parent
CATALOGO = RAIZ / "catalogo.yml"
ESTADO = RAIZ / "estado.json"
STATUS = RAIZ / "STATUS.md"
ALTERACOES = RAIZ / "ALTERACOES.md"

BRASILIA = timezone(timedelta(hours=-3))
USER_AGENT = (
    "Mozilla/5.0 (compatible; VadeMecumEscritorio/1.0; "
    "+https://github.com/karlomurillo/vade-mecum)"
)
PAUSA_ENTRE_NORMAS = 3  # segundos, para não sobrecarregar os sites oficiais

# Aumente este número sempre que mudar a forma de converter o texto. Na
# execução seguinte, os textos são refeitos sem que a diferença seja
# registrada como alteração legislativa em ALTERACOES.md.
VERSAO_CONVERSAO = 5

# Quantas vezes baixar a mesma página procurando a versão já guardada
# (os servidores do Planalto entregam versões diferentes da mesma norma).
TENTATIVAS_POR_FONTE = 5
DIAS_TOLERANCIA = 3

# Marcadores internos usados durante a conversão
PARAGRAFO = " "
QUEBRA = " "

BLOCOS = {
    "p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "table",
    "blockquote", "center", "ul", "ol", "dl", "dt", "dd", "section",
    "article", "header", "footer", "pre", "hr",
}

RE_ARTIGO = re.compile(
    r"^\s*(?:~~)?\s*(?:Art\.?|Artigo|ARTIGO)\s*(\d[\d.]*)\s*(?:º|°|o)?\s*(-\s*[A-Z]{1,3})?",
)


# ---------------------------------------------------------------- utilidades

def agora() -> datetime:
    return datetime.now(BRASILIA)


def carregar_catalogo() -> list[dict]:
    with CATALOGO.open(encoding="utf-8") as f:
        return yaml.safe_load(f)["normas"]


def carregar_estado() -> dict:
    if ESTADO.exists():
        return json.loads(ESTADO.read_text(encoding="utf-8"))
    return {}


def salvar_estado(estado: dict) -> None:
    ESTADO.write_text(
        json.dumps(estado, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def pasta_da_norma(norma: dict) -> Path:
    return RAIZ / norma["esfera"] / norma["id"]


def numero_da_norma(titulo: str) -> str | None:
    """'Lei nº 8.245, de ...' → '8.245'. Usado para conferir a página."""
    m = re.search(r"n[º°o]\s*([\d.]+)", titulo, re.IGNORECASE)
    return m.group(1).rstrip(".") if m else None


# ---------------------------------------------------------------- download

RE_QUADRO_ALESC = re.compile(rb'<iframe[^>]+src="(/ato-normativo/\d+/(?:documento|compilado))"')


def _quadro_alesc(url_final: str, conteudo: bytes) -> str | None:
    """No portal da ALESC lançado em dezembro de 2026, os endereços antigos
    (/html/AAAA/NNNN_AAAA_lei.html) redirecionam para /ato-normativo/ID, uma
    página que só mostra o texto num iframe (/ato-normativo/ID/documento).
    Devolve o endereço desse iframe, ou None se não for o caso."""
    if "leis.alesc.sc.gov.br/ato-normativo/" not in url_final:
        return None
    m = RE_QUADRO_ALESC.search(conteudo)
    return urljoin(url_final, m.group(1).decode()) if m else None


# Site fora do ar: depois de FALHAS_PARA_PULAR normas seguidas sem conseguir
# baixar de um mesmo site, as demais normas dele são puladas nesta coleta (o
# texto guardado fica como está), para que um site travado não estoure o
# tempo da coleta inteira.
FALHAS_PARA_PULAR = 3
_falhas_seguidas: dict[str, int] = {}


def _site(url: str) -> str:
    from urllib.parse import urlparse
    return urlparse(url).netloc.lower()


def baixar(url: str) -> bytes:
    sessao = requests.Session()
    sessao.headers.update({
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "pt-BR,pt;q=0.9",
    })
    ultimo_erro: Exception | None = None
    for tentativa in range(3):
        try:
            r = sessao.get(url, timeout=90)
            if r.status_code == 200 and r.content:
                interno = _quadro_alesc(r.url, r.content)
                if interno:  # portal novo da ALESC (12/2026): o texto vem num iframe
                    return baixar(interno)
                return r.content
            if r.status_code in (404, 410):  # endereço não existe: não insiste
                raise RuntimeError(f"HTTP {r.status_code} (página inexistente)")
            ultimo_erro = RuntimeError(f"HTTP {r.status_code}")
        except requests.RequestException as e:
            ultimo_erro = e
        time.sleep(5 * (tentativa + 1))
    raise RuntimeError(f"falha ao baixar {url}: {ultimo_erro}")


# ---------------------------------------------------------------- conversão

def _tachado(tag: Tag) -> bool:
    if tag.name in ("strike", "s", "del"):
        return True
    estilo = (tag.get("style") or "").replace(" ", "").lower()
    return "line-through" in estilo


def _tem_ancestral_tachado(tag: Tag) -> bool:
    pai = tag.parent
    while isinstance(pai, Tag):
        if _tachado(pai):
            return True
        pai = pai.parent
    return False


def codificacao(conteudo: bytes) -> str:
    """Codificação da página. Sem declaração, não deixa a biblioteca adivinhar
    (ela erra nas páginas do Planalto): usa UTF-8 se for válido, senão
    Windows-1252, o padrão dos sites oficiais antigos."""
    # Páginas gravadas em UTF-16 (ex.: Lei Maria da Penha no Planalto)
    if conteudo[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return "utf-16"
    if conteudo[:200].count(b"\x00") > 50:
        return "utf-16-le" if conteudo[1:2] == b"\x00" else "utf-16-be"
    m = re.search(rb'charset\s*=\s*["\']?([\w-]+)', conteudo[:5000], re.IGNORECASE)
    if m:
        declarada = m.group(1).decode("ascii", "ignore").lower()
        if declarada in ("iso-8859-1", "latin-1", "latin1", "us-ascii", "ascii"):
            return "windows-1252"  # os navegadores tratam assim
        return declarada
    try:
        conteudo.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        return "windows-1252"


# Início de dispositivo (artigo, parágrafo, inciso, alínea), para manter o
# número quando o dispositivo inteiro foi revogado e tachado.
RE_DISPOSITIVO = re.compile(
    r"^\s*(Art\.?\s*\d[\d.]*\s*(?:º|°|o)?(?:\s*-\s*[A-Z]{1,3})?\s*\.?"
    r"|§\s*\d+\s*(?:º|°|o)?(?:\s*-\s*[A-Z]{1,3})?\s*\.?"
    r"|Parágrafo único\.?"
    r"|[IVXLCDM]+(?:\s*-\s*[A-Z])?\s*[-–—]"
    r"|[a-z]\))"
)
REVOGADO_INI, REVOGADO_FIM = "", ""
HIFEN = ""


def html_para_texto(conteudo: bytes, manter_revogados: bool) -> str:
    """Converte a página oficial em texto corrido, um parágrafo por bloco."""
    # Algumas páginas do Planalto (ex.: Código Civil) têm </body></html> no
    # meio do texto; o leitor pararia ali. Esses fechamentos são descartados.
    conteudo = re.sub(rb"</\s*(?:body|html)\s*>", b"", conteudo, flags=re.IGNORECASE)
    sopa = BeautifulSoup(conteudo, "lxml", from_encoding=codificacao(conteudo))

    for lixo in sopa(["script", "style", "head", "noscript", "iframe"]):
        lixo.decompose()
    for comentario in sopa.find_all(string=lambda s: isinstance(s, Comment)):
        comentario.extract()

    # Trechos tachados: removidos (vigente) ou marcados com ~~ (histórico)
    tachados = [t for t in sopa.find_all(True) if _tachado(t)]
    externos = [t for t in tachados if not _tem_ancestral_tachado(t)]
    for t in externos:
        if manter_revogados:
            t.insert(0, NavigableString("~~"))
            t.append(NavigableString("~~"))
            t.unwrap()
        else:
            # Guarda só o número do dispositivo; se a linha não tiver mais
            # nada fora do tachado (redação antiga seguida da nova), ela some.
            m = RE_DISPOSITIVO.match(t.get_text(" "))
            marca = REVOGADO_INI + (m.group(1).strip() if m else "") + REVOGADO_FIM
            t.replace_with(NavigableString(marca))

    # Espaços do código-fonte não têm valor: normaliza dentro de cada trecho
    for trecho in sopa.find_all(string=True):
        if trecho.parent and trecho.parent.name == "pre":
            continue
        novo = re.sub(r"[\s ]+", " ", str(trecho))
        if novo != str(trecho):
            trecho.replace_with(NavigableString(novo))

    # Hífen de palavra isolado em itálico ("regula <i>-</i> se", "sub <i>-</i>
    # rogado") → "regula-se". Os espaços em volta são retirados no fim.
    for italico in sopa.find_all(["i", "em"]):
        if italico.get_text().strip() in ("-", "‑"):
            italico.replace_with(NavigableString(HIFEN))

    # Ordinal sobrescrito (<sup>o</sup>, <u><sup>o</sup></u>) → º / ª,
    # para que "Art. 1<sup>o</sup>" vire "Art. 1º" como no restante da base.
    for sup in sopa.find_all("sup"):
        conteudo_sup = sup.get_text().strip()
        if conteudo_sup in ("o", "º", "°"):
            sup.replace_with(NavigableString("º"))
        elif conteudo_sup in ("a", "ª"):
            sup.replace_with(NavigableString("ª"))

    for br in sopa.find_all("br"):
        br.replace_with(NavigableString(QUEBRA))
    for celula in sopa.find_all(["td", "th"]):
        celula.append(NavigableString(" | "))
    for bloco in sopa.find_all(BLOCOS):
        bloco.insert_before(NavigableString(PARAGRAFO))
        bloco.insert_after(NavigableString(PARAGRAFO))

    corpo = sopa.body or sopa
    texto = corpo.get_text("")

    linhas: list[str] = []
    for paragrafo in texto.split(PARAGRAFO):
        for linha in paragrafo.split(QUEBRA):
            linha = re.sub(r"\s*" + HIFEN + r"\s*", "-", linha)
            linha = re.sub(r" {2,}", " ", linha).strip()
            # "Art . 1º" / "Art 1º" (tipografia antiga do Planalto) → "Art. 1º"
            linha = re.sub(r"^(~~\s*)?Art\s*\.?\s*(?=\d)", r"\1Art. ", linha)
            linha = re.sub(r"(\s*\|\s*)+$", "", linha)  # sobra de tabela
            linha = re.sub(r"~~\s*~~", "", linha).strip()  # tachado vazio
            linha = _resolver_revogados(linha)
            if linha and linha != "~~":
                linhas.append(linha)
        linhas.append("")

    # Junta parágrafos, sem linhas em branco repetidas
    saida: list[str] = []
    for linha in linhas:
        if linha == "" and (not saida or saida[-1] == ""):
            continue
        saida.append(linha)
    return "\n".join(saida).strip() + "\n"


def _resolver_revogados(linha: str) -> str:
    """Linha só com tachado → some. Linha com tachado + nota de revogação →
    'Art. 194. (Revogado pela Lei ...)'."""
    if REVOGADO_INI not in linha:
        return linha
    padrao = re.escape(REVOGADO_INI) + r"(.*?)" + re.escape(REVOGADO_FIM)
    sem_tachado = re.sub(r"\s{2,}", " ", re.sub(padrao, "", linha)).strip()
    resto = sem_tachado.strip(" .;,:")
    if not resto:
        return ""
    numeros = [n for n in re.findall(padrao, linha) if n]
    if not numeros or not resto.startswith("("):
        return sem_tachado
    # Sobrou só nota. Se é de revogação/veto, o dispositivo deixou de existir:
    # repõe o número ("Art. 194. (Revogado pela ...)"). Outras notas, como
    # "(Vigência encerrada)" de MP caduca, referem-se à redação tachada e
    # ficam só no texto-com-revogados.
    if not re.match(r"\(\s*(Revogad|Vetad|Suprimid|Exclu[ií]d)", resto, re.IGNORECASE):
        return ""
    numero = numeros[0]
    if numero[-1] not in ".-–—)":
        numero += "."
    return f"{numero} {resto}".strip()


def cabecalho(norma: dict, fonte: str, vigente: bool, revogada: bool = False, pdf: bool = False) -> str:
    titulo = norma["titulo"]
    if norma.get("apelido"):
        titulo += f" ({norma['apelido']})"
    if pdf:
        explicacao = (
            "Texto extraído do PDF consolidado oficial. As notas de rodapé da "
            "edição oficial (alterações, inclusões, remissões) estão ao final, "
            "em \"Notas da edição oficial\"; no texto, [n] indica a nota."
        )
    elif vigente and revogada:
        explicacao = (
            "Norma revogada: último texto da compilação oficial, sem as marcas "
            "de tachado, só para consulta. Ver o aviso abaixo."
        )
    elif vigente:
        explicacao = (
            "Redação vigente: os trechos tachados na compilação oficial "
            "(revogados ou com redação anterior) foram removidos. "
            "Para vê-los, abra texto-com-revogados.md."
        )
    else:
        explicacao = (
            "Texto integral da compilação oficial. Trechos tachados "
            "(revogados ou com redação anterior) aparecem entre ~~ ~~."
        )
    return (
        f"# {titulo}\n\n"
        f"> Fonte oficial: {fonte}\n"
        f"> {explicacao}\n"
        f"> Cópia para consulta. Não substitui a publicação oficial (Diário Oficial, DEOAB, DJe).\n\n"
        f"---\n\n"
    )


def _e_pdf(conteudo: bytes) -> bool:
    return conteudo[:5] == b"%PDF-"


def texto_de_pdf(conteudo: bytes) -> str:
    """Corpo do PDF + notas de rodapé da edição oficial ao final."""
    from pdf_texto import pdf_para_texto  # só carrega o PyMuPDF quando há PDF
    corpo, notas = pdf_para_texto(conteudo)
    if notas:
        corpo += "\n## Notas da edição oficial\n\n" + "\n\n".join(notas) + "\n"
    return corpo


def _converter_e_conferir(norma: dict, conteudo: bytes, anterior: str | None) -> tuple[str, bool]:
    """(texto vigente, revogada?) — levanta erro se não for a norma."""
    if _e_pdf(conteudo):
        texto = texto_de_pdf(conteudo)
        conferir(norma, texto, anterior)
        return texto, False
    conteudo = _limpar_original(conteudo)
    texto = html_para_texto(conteudo, manter_revogados=False)
    try:
        conferir(norma, texto, anterior, conteudo)
        return texto, False
    except ValueError:
        revogada = _texto_de_norma_revogada(norma, conteudo, anterior)
        if revogada is None:
            raise
        return revogada, True


def descobrir_fonte(regra: dict) -> str:
    """Abre uma página índice e devolve o primeiro link que casa com o padrão
    (ex.: o PDF mais recente do Código de Normas extrajudicial do TJSC)."""
    from urllib.parse import urljoin
    pagina = regra["pagina"]
    html = baixar(pagina).decode("utf-8", "replace")
    for m in re.finditer(r'href="([^"]+)"', html):
        link = m.group(1).replace("&amp;", "&")
        if re.search(regra["padrao"], link):
            return urljoin(pagina, link)
    raise RuntimeError("nenhum link casou com o padrão")


AVISO_REVOGADA = (
    "**NORMA REVOGADA.** A compilação oficial apresenta todo o texto tachado. "
    "Abaixo está o último texto, sem as marcas de tachado, só para consulta "
    "(por exemplo, para fatos, contratos ou editais anteriores à revogação). "
    "A nota de revogação aparece no início do texto.\n\n"
)


def _texto_de_norma_revogada(norma: dict, conteudo: bytes, anterior: str | None) -> str | None:
    """Norma revogada por inteiro: o texto vigente fica vazio porque tudo está
    tachado. Se a página traz nota de revogação e o texto tachado é a norma
    completa, devolve esse texto (sem as marcas) precedido de aviso."""
    historico = html_para_texto(conteudo, manter_revogados=True)
    if not re.search(r"Revogad[oa]", historico[:4000], re.IGNORECASE):
        return None
    texto = re.sub(r"~~", "", historico)
    texto = "\n".join(re.sub(r" {2,}", " ", l).strip() for l in texto.splitlines()) + "\n"
    try:
        conferir(norma, texto, None, conteudo)
    except ValueError:
        return None
    return AVISO_REVOGADA + texto


def conferir(norma: dict, texto: str, anterior: str | None, html: bytes = b"") -> None:
    """Recusa páginas que não parecem ser a norma (erro, bloqueio, captcha)
    e conversões que perderam parte do texto."""
    minimo = norma.get("min_caracteres", 2000)
    if len(texto) < minimo:
        raise ValueError(f"texto curto demais ({len(texto)} caracteres)")
    artigos = sum(1 for l in texto.splitlines() if RE_ARTIGO.match(l))
    if artigos < 3:
        raise ValueError(f"poucos artigos encontrados ({artigos})")
    # O Planalto marca cada artigo com uma âncora <a name="artNN">. Se a
    # conversão trouxe bem menos artigos do que âncoras, o texto foi cortado.
    ancoras = len(set(re.findall(rb'name="?art(\d+)', html, flags=re.IGNORECASE)))
    if ancoras >= 20 and artigos < 0.8 * ancoras:
        raise ValueError(
            f"conversão incompleta: {artigos} artigos no texto para "
            f"{ancoras} âncoras de artigo na página"
        )
    numero = numero_da_norma(norma["titulo"])
    if numero:
        sem_ponto = numero.replace(".", "")
        if numero not in texto and sem_ponto not in texto:
            raise ValueError(f"número da norma ({numero}) não aparece na página")
    if anterior and len(texto) < 0.6 * len(anterior):
        raise ValueError(
            f"texto encolheu demais ({len(texto)} contra {len(anterior)} "
            "caracteres) — mantida a versão anterior"
        )


# ---------------------------------------------------------------- mudanças

def _artigo_por_linha(linhas: list[str]) -> list[str | None]:
    atual: str | None = None
    resultado = []
    for linha in linhas:
        m = RE_ARTIGO.match(linha)
        if m:
            atual = "art. " + m.group(1).rstrip(".") + (m.group(2) or "").replace(" ", "")
        resultado.append(atual)
    return resultado


def _blocos_por_artigo(texto: str) -> list[tuple[str, str]]:
    """[(nome do artigo, essência do texto do artigo até o próximo)], em ordem.
    Nomes repetidos (ex.: ADCT recomeça a numeração) recebem sufixo interno."""
    linhas = texto.splitlines()
    nomes = _artigo_por_linha(linhas)
    blocos: list[tuple[str, list[str]]] = []
    for linha, nome in zip(linhas, nomes):
        nome = nome or "(cabeçalho/preâmbulo)"
        if not blocos or blocos[-1][0] != nome:
            blocos.append((nome, []))
        blocos[-1][1].append(linha)
    vistos: dict[str, int] = {}
    resultado = []
    for nome, conteudo in blocos:
        vistos[nome] = vistos.get(nome, 0) + 1
        chave = nome if vistos[nome] == 1 else f"{nome}#{vistos[nome]}"
        resultado.append((chave, _essencia("\n".join(conteudo))))
    return resultado


def artigos_alterados(antigo: str, novo: str) -> list[str]:
    """Artigos cujo texto mudou (ignorando espaços e formatação), incluídos
    ou suprimidos, na ordem em que aparecem."""
    velhos = dict(_blocos_por_artigo(antigo))
    novos = _blocos_por_artigo(novo)
    afetados: list[str] = []
    for chave, essencia in novos:
        if velhos.get(chave) != essencia:
            afetados.append(chave.split("#")[0] + (" (incluído)" if chave not in velhos else ""))
    chaves_novas = {c for c, _ in novos}
    afetados += [c.split("#")[0] + " (suprimido)" for c in velhos if c not in chaves_novas]
    unicos: list[str] = []
    for a in afetados:
        if a not in unicos:
            unicos.append(a)
    return unicos


def _essencia(texto: str) -> str:
    """Texto reduzido a letras e números, para comparar versões sem contar
    espaços, maiúsculas, pontuação de formatação ou º/°."""
    texto = texto.lower().replace("º", "o").replace("°", "o").replace("ª", "a")
    return re.sub(r"[\W_]+", "", texto)


def _tachados(conteudo: bytes) -> int:
    baixo = conteudo.lower()
    return baixo.count(b"<strike") + baixo.count(b"<del") + baixo.count(b"line-through")


def _limpar_original(conteudo: bytes) -> bytes:
    """Retira da página o script de segurança que o servidor do Planalto
    injeta com um código aleatório a cada acesso."""
    return re.sub(rb'<script id="f5_cspm">.*?</script>', b"", conteudo, flags=re.DOTALL)


def registrar_alteracao(norma: dict, descricao: str) -> None:
    hoje = agora().strftime("%Y-%m-%d")
    nome = norma["titulo"] + (f" ({norma['apelido']})" if norma.get("apelido") else "")
    linha = f"- **{nome}** — {descricao}"

    if ALTERACOES.exists():
        conteudo = ALTERACOES.read_text(encoding="utf-8")
    else:
        conteudo = (
            "# Alterações detectadas\n\n"
            "Registro automático, do mais recente para o mais antigo. "
            "O conteúdo exato de cada mudança fica no histórico do Git "
            "(botão *History* de cada arquivo no GitHub).\n"
        )
    titulo_dia = f"## {hoje}"
    if titulo_dia in conteudo:
        conteudo = conteudo.replace(titulo_dia + "\n", f"{titulo_dia}\n{linha}\n", 1)
    else:
        partes = conteudo.split("\n## ", 1)
        bloco = f"\n{titulo_dia}\n{linha}\n"
        conteudo = partes[0].rstrip("\n") + "\n" + bloco
        if len(partes) == 2:
            conteudo += "\n## " + partes[1]
    ALTERACOES.write_text(conteudo, encoding="utf-8")


# ---------------------------------------------------------------- processamento

def processar(norma: dict, estado: dict, html_local: Path | None = None) -> None:
    pasta = pasta_da_norma(norma)
    arq_vigente = pasta / "texto.md"
    arq_historico = pasta / "texto-com-revogados.md"
    arq_original = pasta / "original.html"
    registro = estado.setdefault(norma["id"], {})
    registro["ultima_tentativa"] = agora().isoformat(timespec="seconds")

    # Norma transcrita e conferida à mão (fonte só em imagem): não é baixada
    # nem reescrita; só aparece no STATUS.
    if norma.get("manual"):
        if not arq_vigente.exists():
            registro.update({"situacao": "ERRO", "erro": "texto.md da transcrição não encontrado"})
            return
        texto = arq_vigente.read_text(encoding="utf-8")
        if registro.get("situacao") != "OK":
            registrar_alteracao(norma, f"incluída na base ({norma.get('rotulo_manual', 'transcrição conferida do Diário Oficial')}).")
            registro["ultima_alteracao"] = agora().strftime("%Y-%m-%d")
        registro.update({
            "situacao": "OK", "erro": None, "aviso": None, "manual": True,
            "rotulo": norma.get("rotulo_manual", "transcrição conferida"),
            "fonte": norma["fontes"][0] if norma.get("fontes") else None,
            "ultima_coleta_ok": registro.get("ultima_coleta_ok") or agora().isoformat(timespec="seconds"),
            "artigos": sum(1 for l in texto.splitlines() if RE_ARTIGO.match(l)),
            "caracteres": len(texto),
        })
        print(f"[OK] {norma['id']}: transcrição manual mantida")
        return

    anterior = arq_vigente.read_text(encoding="utf-8") if arq_vigente.exists() else None
    corpo_anterior = anterior.split("---\n\n", 1)[-1] if anterior else None
    mesma_conversao = registro.get("versao_conversao") == VERSAO_CONVERSAO
    essencia_anterior = _essencia(corpo_anterior) if corpo_anterior and mesma_conversao else None

    # O Planalto tem servidores que entregam versões diferentes da mesma página
    # (uma com as redações antigas tachadas, outra só com o texto atual). Para
    # não registrar "alterações" que são só troca de servidor, baixa algumas
    # vezes: se alguma cópia bater com o texto guardado, nada mudou. Se nenhuma
    # bater, fica a cópia com mais histórico (mais trechos tachados).
    erros: list[str] = []
    escolhido: dict | None = None
    fontes = [str(html_local)] if html_local else list(norma.get("fontes", []))
    sites = {_site(f) for f in fontes} if not html_local else set()
    if sites and all(_falhas_seguidas.get(x, 0) >= FALHAS_PARA_PULAR for x in sites):
        registro["situacao"] = "ERRO"
        registro["erro"] = (f"não tentada nesta coleta: {', '.join(sorted(sites))} falhou em "
                            f"{FALHAS_PARA_PULAR} normas seguidas (site provavelmente fora do ar); "
                            "o texto guardado foi mantido")
        print(f"[ERRO] {norma['id']}: {registro['erro']}", file=sys.stderr)
        return
    if norma.get("descobrir") and not html_local:
        try:
            fontes.insert(0, descobrir_fonte(norma["descobrir"]))
        except Exception as e:
            erros.append(f"descoberta em {norma['descobrir'].get('pagina')}: {e}")
    for fonte in fontes:
        if not html_local and _falhas_seguidas.get(_site(fonte), 0) >= FALHAS_PARA_PULAR:
            erros.append(f"{fonte}: não tentada (site fora do ar nesta coleta)")
            continue
        candidatos: list[dict] = []
        for tentativa in range(1 if html_local else TENTATIVAS_POR_FONTE):
            if tentativa:
                time.sleep(2)
            try:
                conteudo = html_local.read_bytes() if html_local else baixar(fonte)
                corpo_vigente, revogada = _converter_e_conferir(norma, conteudo, corpo_anterior)
                if not _e_pdf(conteudo):
                    conteudo = _limpar_original(conteudo)
            except Exception as e:
                # Página inexistente ou que não é a norma: passa à próxima fonte
                # (falhas de rede já foram repetidas dentro de baixar()).
                erros.append(f"{fonte}: {e}")
                break
            c = {"fonte": fonte, "conteudo": conteudo, "vigente": corpo_vigente,
                 "essencia": _essencia(corpo_vigente),
                 "tachados": 0 if _e_pdf(conteudo) else _tachados(conteudo),
                 "revogada": revogada}
            candidatos.append(c)
            if essencia_anterior and c["essencia"] == essencia_anterior:
                break
            # Sem versão guardada comparável (norma nova ou programa mudou):
            # duas cópias iguais bastam; só continua se os servidores divergirem.
            if not essencia_anterior and len(candidatos) >= 2 and \
                    candidatos[-1]["essencia"] == candidatos[-2]["essencia"]:
                break
        if candidatos:
            iguais = [c for c in candidatos if c["essencia"] == essencia_anterior]
            escolhido = iguais[0] if iguais else max(candidatos, key=lambda c: c["tachados"])
            break
    for x in sites:
        if escolhido and _site(escolhido["fonte"]) == x:
            _falhas_seguidas[x] = 0
        elif not escolhido:
            _falhas_seguidas[x] = _falhas_seguidas.get(x, 0) + 1
    if not escolhido:
        registro["situacao"] = "ERRO"
        registro["erro"] = " | ".join(erros)
        print(f"[ERRO] {norma['id']}: {registro['erro']}", file=sys.stderr)
        return

    fonte, conteudo, corpo_vigente = escolhido["fonte"], escolhido["conteudo"], escolhido["vigente"]
    inalterada = essencia_anterior is not None and escolhido["essencia"] == essencia_anterior

    # Guardada a versão com histórico e o servidor só entregou a versão sem
    # histórico: provável troca de servidor, não mudança da lei. Mantém a
    # guardada por até DIAS_TOLERANCIA dias; depois disso, aceita a nova.
    registro["aviso"] = None
    if (not inalterada and essencia_anterior is not None and arq_original.exists()
            and _tachados(arq_original.read_bytes()) >= 20 and escolhido["tachados"] <= 2):
        dias = registro.get("dias_versao_divergente", 0) + 1
        registro["dias_versao_divergente"] = dias
        if dias <= DIAS_TOLERANCIA:
            registro["aviso"] = (
                f"o Planalto entregou só a versão sem histórico ({dias}º dia); "
                "mantida a versão guardada"
            )
            inalterada = True
    else:
        registro["dias_versao_divergente"] = 0

    if not inalterada:
        pasta.mkdir(parents=True, exist_ok=True)
        if anterior is None:
            registrar_alteracao(norma, "incluída na base.")
            registro["ultima_alteracao"] = agora().strftime("%Y-%m-%d")
        elif not mesma_conversao:
            pass  # programa mudou: texto refeito, sem registrar como alteração da lei
        else:
            artigos = artigos_alterados(corpo_anterior, corpo_vigente)
            registrar_alteracao(norma, "texto vigente alterado em: " + ", ".join(artigos[:40])
                                + (" e outros." if len(artigos) > 40 else "."))
            registro["ultima_alteracao"] = agora().strftime("%Y-%m-%d")

        eh_pdf = _e_pdf(conteudo)
        arq_vigente.write_text(cabecalho(norma, fonte, True, escolhido["revogada"], eh_pdf) + corpo_vigente,
                               encoding="utf-8")
        if eh_pdf:
            # PDF não marca trechos revogados com tachado: não há texto-com-revogados
            arq_historico.unlink(missing_ok=True)
        else:
            corpo_historico = html_para_texto(conteudo, manter_revogados=True)
            arq_historico.write_text(cabecalho(norma, fonte, vigente=False) + corpo_historico, encoding="utf-8")
        if not html_local:
            (pasta / "original.html").unlink(missing_ok=True)
            (pasta / "original.pdf").unlink(missing_ok=True)
            (pasta / ("original.pdf" if eh_pdf else "original.html")).write_bytes(conteudo)
    else:
        # Mesmo texto: mantém os arquivos guardados como estão (evita trocar
        # de versão de servidor todo dia por diferenças só de formatação).
        corpo_vigente = corpo_anterior
        # Só o cabeçalho mudou (ex.: novo texto explicativo): regrava só ele.
        fonte_guardada = registro.get("fonte") or fonte
        novo_cab = cabecalho(norma, fonte_guardada, True, escolhido["revogada"], _e_pdf(escolhido["conteudo"]))
        if anterior and not anterior.startswith(novo_cab):
            arq_vigente.write_text(novo_cab + corpo_anterior, encoding="utf-8")
            fonte = fonte_guardada

    registro.update({
        "situacao": "OK",
        "erro": None,
        "versao_conversao": VERSAO_CONVERSAO,
        "revogada": escolhido["revogada"],
        "fonte": fonte,
        "ultima_coleta_ok": agora().isoformat(timespec="seconds"),
        "artigos": sum(1 for l in corpo_vigente.splitlines() if RE_ARTIGO.match(l)),
        "caracteres": len(corpo_vigente),
    })
    print(f"[OK] {norma['id']}: {registro['artigos']} artigos, {registro['caracteres']} caracteres")


def escrever_status(normas: list[dict], estado: dict) -> None:
    linhas = [
        "# Situação da base",
        "",
        f"Última execução: **{agora().strftime('%d/%m/%Y %H:%M')}** (horário de Brasília).",
        "",
        "| Norma | Pasta | Situação | Última coleta OK | Última alteração | Artigos |",
        "|---|---|---|---|---|---|",
    ]
    for n in normas:
        r = estado.get(n["id"], {})
        nome = n["titulo"] + (f" — {n['apelido']}" if n.get("apelido") else "")
        situacao = r.get("situacao", "—")
        if situacao == "ERRO":
            situacao = "⚠️ ERRO"
        elif r.get("aviso"):
            situacao = "OK (ver aviso)"
        elif r.get("revogada"):
            situacao = "REVOGADA"
        elif r.get("manual"):
            situacao = f"OK ({r.get('rotulo') or 'transcrição conferida'})"
        coleta = r.get("ultima_coleta_ok", "—")[:10]
        linhas.append(
            f"| {nome} | `{n['esfera']}/{n['id']}` | {situacao} | {coleta} "
            f"| {r.get('ultima_alteracao', '—')} | {r.get('artigos', '—')} |"
        )
    erros = [(n["id"], estado[n["id"]]["erro"]) for n in normas
             if estado.get(n["id"], {}).get("situacao") == "ERRO"]
    if erros:
        linhas += ["", "## Erros da última execução", ""]
        linhas += [f"- `{i}`: {e}" for i, e in erros]
    avisos = [(n["id"], estado[n["id"]]["aviso"]) for n in normas
              if estado.get(n["id"], {}).get("aviso")]
    if avisos:
        linhas += ["", "## Avisos", ""]
        linhas += [f"- `{i}`: {a}" for i, a in avisos]
    STATUS.write_text("\n".join(linhas) + "\n", encoding="utf-8")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("ids", nargs="*", help="ids das normas (padrão: todas)")
    p.add_argument("--arquivo", type=Path, help="HTML local para converter (teste)")
    p.add_argument("--id", help="id da norma do HTML local")
    args = p.parse_args()

    normas = carregar_catalogo()
    estado = carregar_estado()

    if args.arquivo:
        norma = next(n for n in normas if n["id"] == args.id)
        processar(norma, estado, html_local=args.arquivo)
        return 0

    escolhidas = [n for n in normas if not args.ids or n["id"] in args.ids]
    for i, norma in enumerate(escolhidas):
        if i:
            time.sleep(PAUSA_ENTRE_NORMAS)
        processar(norma, estado)

    salvar_estado(estado)
    escrever_status(normas, estado)
    falhas = sum(1 for n in escolhidas if estado[n["id"]]["situacao"] == "ERRO")
    print(f"Concluído: {len(escolhidas) - falhas} OK, {falhas} com erro.")
    return 0  # erros ficam no STATUS.md; não derruba a atualização das demais


if __name__ == "__main__":
    sys.exit(main())
