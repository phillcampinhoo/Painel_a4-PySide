"""Núcleo do Painel A4: abre a imagem, planeja a divisão em folhas e gera o PDF.

Não depende do Qt, então pode ser testado e reaproveitado fora da interface.
"""

from __future__ import annotations

import io
import math
import os
import re
import threading
from collections import deque
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageOps
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

# Limite alto, mas que ainda protege contra arquivos feitos para estourar a memória.
Image.MAX_IMAGE_PIXELS = 500_000_000

G = 10  # aba de colagem (mm)
LIM = 200  # brilho abaixo disso = desenho
LIM_COR = 70  # cores vivas (diferença entre o canal mais forte e o mais fraco) = desenho
AREA_MIN_MM2 = 0.1  # menos desenho que isso (em mm², no tamanho final) = folha em branco
PX_MIN = 3  # e nunca menos que 3 pixels, para ignorar sujeira de digitalização
DPI_PREVIA_PDF = 200  # resolução usada para mostrar PDFs na tela
DPI_PADRAO = 200
AMPLIACAO_MAX = 3  # não amplia imagens além de 3x: acima disso só aumenta o arquivo

# papéis (largura x altura em mm, em pé)
PAPEIS = {
    "A4": (210, 297),
    "A3": (297, 420),
    "A5": (148, 210),
    "Carta": (216, 279),
    "Ofício": (216, 330),
    "Legal": (216, 356),
    "Tabloide": (279, 432),
}
# espaço da folha que não recebe imagem: aba de colagem + margens da impressora (laterais)
# e cabeçalho/rodapé com textos (altura)
SOBRA_L, SOBRA_A = 40, 47

# O pdfium não pode ser chamado por duas threads ao mesmo tempo, nem com documentos diferentes.
_TRAVA_PDFIUM = threading.Lock()


class Cancelado(Exception):
    """A geração do PDF foi interrompida."""


# ───────────────────────────── fonte do PDF ─────────────────────────────

CAMINHOS_FONTE = [
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]


def _registrar_fonte():
    """Procura uma fonte com acentos e ✂ (macOS, Linux). Se não achar, usa Helvetica sem a tesoura."""
    for caminho in CAMINHOS_FONTE:
        if not os.path.exists(caminho):
            continue
        try:
            fonte = TTFont("PainelFonte", caminho)
            pdfmetrics.registerFont(fonte)
        except Exception:
            continue
        tesoura = 0x2702 in getattr(fonte.face, "charToGlyph", {})
        return "PainelFonte", tesoura
    return "Helvetica-Bold", False


FONTE, TESOURA = _registrar_fonte()


# ───────────────────────────── abrir a imagem ─────────────────────────────


@dataclass
class Fonte:
    """Arquivo aberto.

    `imagem` é usada na prévia e no planejamento. Se o arquivo for um PDF, `pdf` guarda o
    caminho para renderizar cada folha direto do vetor, na resolução final.
    """

    imagem: Image.Image
    paginas: int = 1
    pdf: str | None = None
    pdf_escala: float = 1.0  # pixels de `imagem` por ponto do PDF


def carregar(caminho: str) -> Fonte:
    """Abre uma imagem ou a 1ª página de um PDF, com fundo branco."""
    if caminho.lower().endswith(".pdf"):
        import pypdfium2 as pdfium

        escala = DPI_PREVIA_PDF / 72
        with _TRAVA_PDFIUM:
            doc = pdfium.PdfDocument(caminho)
            try:
                paginas = len(doc)
                pagina = doc[0]
                try:
                    img = pagina.render(scale=escala).to_pil().convert("RGB")
                    girada = pagina.get_rotation() != 0
                finally:
                    pagina.close()
            finally:
                doc.close()
        # em páginas giradas o recorte do pdfium usa outra referência: fica só com o raster
        return Fonte(img, paginas, None if girada else caminho, escala)

    with Image.open(caminho) as bruta:
        img = ImageOps.exif_transpose(bruta)
        img.load()
    if img.mode in ("RGBA", "LA", "PA", "P"):
        rgba = img.convert("RGBA")
        fundo = Image.new("RGB", rgba.size, "white")
        fundo.paste(rgba, mask=rgba.getchannel("A"))
        return Fonte(fundo)
    return Fonte(img.convert("RGB"))


def mascara_desenho(img: Image.Image) -> Image.Image:
    """Máscara (modo L) com 255 onde há desenho.

    Conta como desenho o que é escuro (brilho < LIM) ou tem cor viva (diferença entre os
    canais >= LIM_COR). Só o brilho não basta: amarelo puro tem brilho ~200 e sumiria.
    Papel creme ou envelhecido tem pouca diferença entre os canais e continua sendo fundo.
    """
    img = img.convert("RGB")
    r, g, b = img.split()
    forte = ImageChops.lighter(ImageChops.lighter(r, g), b)
    fraco = ImageChops.darker(ImageChops.darker(r, g), b)
    escuro = img.convert("L").point(lambda v: 255 if v < LIM else 0)
    colorido = ImageChops.subtract(forte, fraco).point(lambda v: 255 if v >= LIM_COR else 0)
    return ImageChops.lighter(escuro, colorido)


@dataclass
class Figura:
    """A parte da imagem que vira o painel (sem as margens brancas, se pedido)."""

    fonte: Fonte
    caixa: tuple[int, int, int, int]  # recorte dentro de fonte.imagem, em pixels
    imagem: Image.Image
    mascara: Image.Image


def preparar_figura(fonte: Fonte, mascara: Image.Image, recortar: bool = True) -> Figura:
    caixa = mascara.getbbox() if recortar else None
    if caixa is None:
        caixa = (0, 0, *fonte.imagem.size)
    return Figura(fonte, caixa, fonte.imagem.crop(caixa), mascara.crop(caixa))


class _Recortador:
    """Entrega um pedaço da figura já no tamanho final.

    Imagens: redimensiona só o pedaço (sem ampliar a imagem inteira na memória).
    PDFs: renderiza só o pedaço, direto do vetor.
    """

    def __init__(self, figura: Figura):
        self.figura = figura
        self._doc = None
        self._pagina = None

    def __enter__(self):
        if self.figura.fonte.pdf:
            import pypdfium2 as pdfium

            with _TRAVA_PDFIUM:
                self._doc = pdfium.PdfDocument(self.figura.fonte.pdf)
                self._pagina = self._doc[0]
        return self

    def __exit__(self, *_):
        if self._doc is not None:
            with _TRAVA_PDFIUM:
                self._pagina.close()
                self._doc.close()
            self._doc = self._pagina = None

    def __call__(self, frac, tamanho):
        """`frac` = (x0, y0, x1, y1) em frações da figura; `tamanho` = (largura, altura) em px."""
        x0, y0, x1, y1 = self.figura.caixa
        cw, ch = x1 - x0, y1 - y0
        caixa = (x0 + frac[0] * cw, y0 + frac[1] * ch, x0 + frac[2] * cw, y0 + frac[3] * ch)
        if self._pagina is None:
            return self.figura.fonte.imagem.resize(tamanho, Image.LANCZOS, box=caixa)

        e = self.figura.fonte.pdf_escala
        px0, py0, px1, py1 = (v / e for v in caixa)  # em pontos, a partir do canto de cima
        with _TRAVA_PDFIUM:
            pw, ph = self._pagina.get_size()
            corte = (max(0, px0), max(0, ph - py1), max(0, pw - px1), max(0, py0))
            escala = tamanho[0] / max(px1 - px0, 1e-6)
            img = self._pagina.render(scale=escala, crop=corte).to_pil().convert("RGB")
        if img.size != tamanho:
            img = img.resize(tamanho, Image.LANCZOS)
        return img


# ───────────────────────────── planejamento ─────────────────────────────


def opcoes_papel(papel="A4", orientacao="auto"):
    """Devolve {nome: (larg. folha, alt. folha, larg. máx. imagem, alt. máx. imagem)} em mm."""
    pw, ph = PAPEIS[papel]
    op = {
        "retrato": (pw, ph, pw - SOBRA_L, ph - SOBRA_A),
        "paisagem": (ph, pw, ph - SOBRA_L, pw - SOBRA_A),
    }
    return op if orientacao == "auto" else {orientacao: op[orientacao]}


@dataclass(frozen=True)
class Plano:
    papel: str
    ori: str  # 'retrato' ou 'paisagem'
    cols: int
    rows: int
    folha_l: float  # tamanho da folha (mm)
    folha_a: float
    larg: float  # tamanho do painel montado (mm)
    alt: float
    parte_l: float  # parte da imagem em cada folha (mm)
    parte_a: float
    manter: frozenset  # folhas impressas, como (linha, coluna)
    ordem: tuple  # as mesmas, na ordem de leitura

    @property
    def total(self):
        return self.rows * self.cols

    @property
    def vazias(self):
        return self.total - len(self.manter)


def _vizinhos(r, k, linhas, colunas):
    for dr, dk in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        if 0 <= r + dr < linhas and 0 <= k + dk < colunas:
            yield (r + dr, k + dk)


def _componentes(celulas, linhas, colunas):
    resto = set(celulas)
    comps = []
    while resto:
        ini = resto.pop()
        comp = {ini}
        fila = deque([ini])
        while fila:
            for nb in _vizinhos(*fila.popleft(), linhas, colunas):
                if nb in resto:
                    resto.discard(nb)
                    comp.add(nb)
                    fila.append(nb)
        comps.append(comp)
    return comps


def _conectar(manter, linhas, colunas):
    """Se as folhas com desenho ficarem soltas, acrescenta as folhas em branco do caminho mais curto."""
    manter = set(manter)
    while True:
        comps = _componentes(manter, linhas, colunas)
        if len(comps) <= 1:
            return manter
        ini = comps[0]
        outras = manter - ini
        anterior = {c: None for c in ini}
        fila = deque(ini)
        fim = None
        while fila:
            atual = fila.popleft()
            if atual in outras:
                fim = atual
                break
            for nb in _vizinhos(*atual, linhas, colunas):
                if nb not in anterior:
                    anterior[nb] = atual
                    fila.append(nb)
        c = anterior[fim]
        while c not in ini:
            manter.add(c)
            c = anterior[c]


def planejar(figura: Figura, medida_cm, eixo="altura", pular_brancas=True, papel="A4", orientacao="auto"):
    img = figura.imagem
    proporcao = img.width / img.height
    if eixo == "altura":
        alt = medida_cm * 10
        larg = alt * proporcao
    else:
        larg = medida_cm * 10
        alt = larg / proporcao
    px_mm = img.height / alt
    limiar = max(PX_MIN, math.ceil(AREA_MIN_MM2 * px_mm**2))

    melhor = None
    for nome, (pw, ph, mw, mh) in opcoes_papel(papel, orientacao).items():
        cols = math.ceil(larg / mw)
        rows = math.ceil(alt / mh)
        tw, th = larg / cols, alt / rows
        todas = {(r, k) for r in range(rows) for k in range(cols)}
        if pular_brancas:
            manter = set()
            for r, k in todas:
                caixa = tuple(int(round(v * px_mm)) for v in (k * tw, r * th, (k + 1) * tw, (r + 1) * th))
                if figura.mascara.crop(caixa).histogram()[255] >= limiar:
                    manter.add((r, k))
            # imagem toda em branco: imprime tudo em vez de um PDF vazio
            manter = _conectar(manter, rows, cols) if manter else todas
        else:
            manter = todas
        chave = (len(manter), cols * rows)
        if melhor is None or chave < melhor[0]:
            melhor = (chave, nome, pw, ph, cols, rows, tw, th, manter)

    _, nome, pw, ph, cols, rows, tw, th, manter = melhor
    ordem = tuple((r, k) for r in range(rows) for k in range(cols) if (r, k) in manter)
    return Plano(papel, nome, cols, rows, pw, ph, larg, alt, tw, th, frozenset(manter), ordem)


# ───────────────────────────── PDF ─────────────────────────────


def nome_arquivo_seguro(texto: str, padrao: str = "Painel") -> str:
    """Tira do texto os caracteres que não podem aparecer em nome de arquivo."""
    limpo = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", texto).strip(" .-")
    return limpo or padrao


def _parece_foto(img: Image.Image) -> bool:
    """Fotos têm milhares de cores; desenhos, poucas. Fotos vão em JPEG, desenhos sem perda."""
    amostra = img.resize((min(256, img.width), min(256, img.height)), Image.NEAREST)
    return amostra.getcolors(maxcolors=8192) is None


def _para_pdf(img: Image.Image, jpeg: bool) -> ImageReader:
    if not jpeg:
        return ImageReader(img)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92)
    buf.seek(0)
    return ImageReader(buf)  # o ReportLab embute o JPEG como está, sem recomprimir


def px_por_mm(figura: Figura, plano: Plano, dpi=DPI_PADRAO) -> float:
    """Resolução das folhas: a pedida, sem ampliar imagens além de AMPLIACAO_MAX."""
    alvo = dpi / 25.4
    if figura.fonte.pdf:
        return alvo  # vetor: renderiza direto na resolução pedida
    return min(alvo, figura.imagem.height / plano.alt * AMPLIACAO_MAX)


def gerar_pdf(figura: Figura, plano: Plano, titulo, saida, dpi=DPI_PADRAO, progresso=None, cancelado=None):
    """Gera o PDF. `progresso(n, total)` é chamado a cada folha; se `cancelado()` devolver
    True, para e levanta Cancelado sem gravar nada."""
    W, H = plano.larg, plano.alt
    tw, th = plano.parte_l, plano.parte_a
    PW, PH = plano.folha_l, plano.folha_a
    ROWS, COLS, MANTER, ordem = plano.rows, plano.cols, plano.manter, plano.ordem
    pxmm = px_por_mm(figura, plano, dpi)
    jpeg = _parece_foto(figura.imagem)
    ox = (PW - tw - G) / 2
    oy = (PH - th + G) / 2

    c = canvas.Canvas(saida, pagesize=(PW * mm, PH * mm))
    c.setTitle(titulo)

    def caber(txt, tam, largura_mm):
        # diminui a letra se o texto não couber na largura (papéis pequenos, como A5)
        w = pdfmetrics.stringWidth(txt, FONTE, tam)
        return tam if w <= largura_mm * mm else max(5, tam * largura_mm * mm / w)

    # página 1: mapa de montagem
    c.setFont(FONTE, 16)
    c.drawString(20 * mm, (PH - 22) * mm, titulo)
    if plano.vazias:
        c.setFont(FONTE, 8)
        c.setFillColorRGB(0.45, 0.45, 0.45)
        c.drawString(
            20 * mm,
            (PH - 29) * mm,
            "Quadros cinza tracejados ficam em branco e não foram impressos (%d)." % plano.vazias,
        )
    gs = min((PW - 40) / W, (PH - 60) / H)
    mw_, mh_ = W * gs, H * gs
    mx, my = (PW - mw_) / 2, 20
    prev = figura.imagem.copy()
    prev.thumbnail((1200, 1200))
    c.drawImage(ImageReader(prev), mx * mm, my * mm, mw_ * mm, mh_ * mm)
    c.setLineWidth(0.8)
    for r in range(ROWS):
        for k in range(COLS):
            if (r, k) in MANTER:
                continue
            x = mx + k * tw * gs
            y = my + mh_ - (r + 1) * th * gs
            c.setStrokeColorRGB(0.6, 0.6, 0.6)
            c.setDash(2, 2)
            c.rect(x * mm, y * mm, tw * gs * mm, th * gs * mm)
            c.setDash()
    c.setStrokeColorRGB(0.85, 0.1, 0.1)
    c.setFillColorRGB(0.85, 0.1, 0.1)
    c.setFont(FONTE, 9)
    for r, k in ordem:
        x = mx + k * tw * gs
        y = my + mh_ - (r + 1) * th * gs
        c.rect(x * mm, y * mm, tw * gs * mm, th * gs * mm)
        c.drawString((x + 1.5) * mm, (y + th * gs - 4.5) * mm, "L%dC%d" % (r + 1, k + 1))
    c.showPage()

    msg = "✂  RECORTE NESTA LINHA  ✂" if TESOURA else ">>  RECORTE NESTA LINHA  <<"
    tamanho = (max(1, round(tw * pxmm)), max(1, round(th * pxmm)))
    with _Recortador(figura) as recortar:
        for n, (r, k) in enumerate(ordem, 1):
            if cancelado and cancelado():
                raise Cancelado()
            pedaco = recortar((k / COLS, r / ROWS, (k + 1) / COLS, (r + 1) / ROWS), tamanho)
            cut_top = (r - 1, k) in MANTER
            cut_left = (r, k - 1) in MANTER
            glue_r = (r, k + 1) in MANTER
            glue_b = (r + 1, k) in MANTER

            c.setFillColorRGB(0.9, 0.9, 0.9)
            if glue_r:
                extra = G if glue_b else 0
                c.rect((ox + tw) * mm, (oy - extra) * mm, G * mm, (th + extra) * mm, stroke=0, fill=1)
            if glue_b:
                c.rect(ox * mm, (oy - G) * mm, tw * mm, G * mm, stroke=0, fill=1)
            c.drawImage(_para_pdf(pedaco, jpeg), ox * mm, oy * mm, tw * mm, th * mm)

            c.setStrokeColorRGB(0.85, 0.1, 0.1)
            c.setLineWidth(0.6)
            c.setDash(3, 2)
            if cut_top:
                c.line((ox - 6) * mm, (oy + th) * mm, (ox + tw + 6) * mm, (oy + th) * mm)
            if cut_left:
                c.line(ox * mm, (oy - 6) * mm, ox * mm, (oy + th + 6) * mm)
            c.setDash()

            larg = tw + G
            cab = "L%dC%d  (linha %d de %d, coluna %d de %d)  —  folha %d de %d" % (
                r + 1,
                k + 1,
                r + 1,
                ROWS,
                k + 1,
                COLS,
                n,
                len(ordem),
            )
            c.setFillColorRGB(0, 0, 0)
            c.setFont(FONTE, caber(cab, 11, larg))
            c.drawString(ox * mm, (oy + th + 9) * mm, cab)

            # rodapé: texto e régua de 5 cm. Se não couberem juntos, a régua (o que mais importa)
            # fica na linha de cima e o texto vai para baixo, longe da borda da folha.
            rod = "Papel %s, imprimir em 100%% (tamanho real). Parte: %.1f x %.1f cm." % (
                plano.papel,
                tw / 10,
                th / 10,
            )
            junto = rod + " Régua:"
            tam = caber(junto, 7.5, larg)
            fim_txt = pdfmetrics.stringWidth(junto, FONTE, tam) / mm + 3
            if fim_txt + 60 <= larg:
                c.setFont(FONTE, tam)
                c.drawString(ox * mm, (oy - G - 6) * mm, junto)
                bx = ox + fim_txt
            else:
                c.setFont(FONTE, caber(rod, 7.5, larg))
                c.drawString(ox * mm, (oy - G - 11) * mm, rod)
                bx = ox
            by = oy - G - 7
            c.setFont(FONTE, 7.5)
            c.setLineWidth(0.6)
            c.line(bx * mm, by * mm, (bx + 50) * mm, by * mm)
            for i in range(6):
                c.line((bx + i * 10) * mm, by * mm, (bx + i * 10) * mm, (by + (2.5 if i % 5 else 3.5)) * mm)
            c.drawString((bx + 51.5) * mm, (by - 0.5) * mm, "5 cm")

            c.setFillColorRGB(0.8, 0.1, 0.1)
            c.setFont(FONTE, 8)
            if cut_top:
                c.drawCentredString((ox + tw / 2) * mm, (oy + th + 2.5) * mm, msg)
            if cut_left:
                c.saveState()
                c.translate((ox - 3) * mm, (oy + th / 2) * mm)
                c.rotate(90)
                c.drawCentredString(0, 0, msg)
                c.restoreState()
            c.setFillColorRGB(0.35, 0.35, 0.35)
            c.setFont(FONTE, 7)
            if glue_r:
                c.saveState()
                c.translate((ox + tw + G / 2 + 1) * mm, (oy + th / 2) * mm)
                c.rotate(-90)
                c.drawCentredString(
                    0, 0, "ABA DE COLAGEM — não recorte (fica sob a folha L%dC%d)" % (r + 1, k + 2)
                )
                c.restoreState()
            if glue_b:
                aba = "ABA DE COLAGEM — não recorte (fica sob a folha L%dC%d)" % (r + 2, k + 1)
                c.setFont(FONTE, caber(aba, 7, tw - 4))
                c.drawCentredString((ox + tw / 2) * mm, (oy - G / 2 - 1) * mm, aba)
            c.showPage()
            if progresso:
                progresso(n, len(ordem))
    c.save()
