import os
import sys

import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageDraw
from reportlab.pdfgen import canvas

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nucleo import (  # noqa: E402
    Cancelado,
    Fonte,
    _conectar,
    _Recortador,
    carregar,
    gerar_pdf,
    mascara_desenho,
    nome_arquivo_seguro,
    planejar,
    preparar_figura,
    px_por_mm,
)


def figura_de(img, recortar=True):
    fonte = Fonte(img.convert("RGB"))
    return preparar_figura(fonte, mascara_desenho(fonte.imagem), recortar)


def paginas_pdf(caminho):
    doc = pdfium.PdfDocument(str(caminho))
    try:
        return len(doc)
    finally:
        doc.close()


# ── o que conta como desenho ──


@pytest.mark.parametrize("cor", [(255, 212, 0), (0, 194, 255), (255, 182, 193), (0, 0, 0), (120, 120, 120)])
def test_cores_contam_como_desenho(cor):
    img = Image.new("RGB", (10, 10), cor)
    assert mascara_desenho(img).getextrema() == (255, 255)


@pytest.mark.parametrize("cor", [(255, 255, 255), (240, 230, 205), (235, 220, 180), (225, 225, 225)])
def test_fundos_claros_nao_contam(cor):
    img = Image.new("RGB", (10, 10), cor)
    assert mascara_desenho(img).getextrema() == (0, 0)


def test_recorte_acha_desenho_amarelo():
    img = Image.new("RGB", (400, 300), "white")
    ImageDraw.Draw(img).rectangle((100, 50, 299, 249), fill=(255, 212, 0))
    assert figura_de(img).caixa == (100, 50, 300, 250)


# ── ligar partes soltas ──


def test_conectar_liga_partes_soltas():
    assert _conectar({(0, 0), (0, 2)}, 1, 3) == {(0, 0), (0, 1), (0, 2)}


def test_conectar_diagonal():
    resultado = _conectar({(0, 0), (2, 2)}, 3, 3)
    assert len(resultado) == 5  # caminho mais curto: 4 passos


def test_conectar_ja_ligadas():
    assert _conectar({(0, 0), (0, 1)}, 2, 2) == {(0, 0), (0, 1)}


# ── planejamento ──


def test_planejar_pula_folhas_em_branco_e_liga_cantos():
    img = Image.new("RGB", (3000, 1000), "white")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 50, 50), fill="black")
    d.rectangle((2949, 949, 2999, 999), fill="black")
    plano = planejar(figura_de(img, recortar=False), 150, "largura", True, "A4", "retrato")
    assert plano.cols == 1 or plano.vazias > 0
    assert (0, 0) in plano.manter
    assert (plano.rows - 1, plano.cols - 1) in plano.manter
    assert len(plano.ordem) == len(plano.manter)


def test_planejar_imagem_toda_branca_imprime_tudo():
    img = Image.new("RGB", (800, 800), "white")
    plano = planejar(figura_de(img, recortar=False), 60, "altura", True)
    assert len(plano.manter) == plano.total > 1


def test_orientacao_automatica_escolhe_menos_folhas():
    img = Image.new("RGB", (3000, 1000), "black")
    plano = planejar(figura_de(img), 30, "altura", True, "A4", "auto")
    assert plano.ori == "paisagem"


def test_tamanho_respeita_medida_e_proporcao():
    img = Image.new("RGB", (2000, 1000), "black")
    plano = planejar(figura_de(img), 50, "largura")
    assert plano.larg == pytest.approx(500)
    assert plano.alt == pytest.approx(250)


# ── recorte das folhas ──


def test_resolucao_limita_ampliacao():
    img = Image.new("RGB", (100, 100), "black")
    fig = figura_de(img)
    plano = planejar(fig, 100)  # 100 px para 1 m: amplia no máximo 3x
    assert px_por_mm(fig, plano, 300) == pytest.approx(100 / 1000 * 3)


def test_resolucao_reduz_imagem_grande():
    img = Image.new("RGB", (6000, 6000), "black")
    fig = figura_de(img)
    plano = planejar(fig, 20)  # 30 px/mm na origem, 200 dpi pedido
    assert px_por_mm(fig, plano, 200) == pytest.approx(200 / 25.4)


def test_recortador_raster_mantem_conteudo():
    img = Image.new("RGB", (200, 100), "white")
    ImageDraw.Draw(img).rectangle((100, 0, 199, 99), fill="black")
    fig = figura_de(img, recortar=False)
    with _Recortador(fig) as rec:
        esquerda = rec((0, 0, 0.5, 1), (300, 300))
        direita = rec((0.5, 0, 1, 1), (300, 300))
    assert esquerda.size == (300, 300)
    assert esquerda.getpixel((150, 150)) == (255, 255, 255)
    assert direita.getpixel((150, 150)) == (0, 0, 0)


# ── PDF ──


def test_gerar_pdf_raster(tmp_path):
    img = Image.new("RGB", (1200, 1800), "white")
    ImageDraw.Draw(img).ellipse((50, 50, 1150, 1750), outline=(255, 212, 0), width=40)
    fig = figura_de(img)
    plano = planejar(fig, 80)
    saida = tmp_path / "painel.pdf"
    chamadas = []
    gerar_pdf(fig, plano, "Teste ç ã", str(saida), progresso=lambda n, t: chamadas.append((n, t)))
    assert paginas_pdf(saida) == 1 + len(plano.ordem)
    assert chamadas[-1] == (len(plano.ordem), len(plano.ordem))


def test_gerar_pdf_foto_em_jpeg_menor(tmp_path):
    import random

    random.seed(1)
    img = Image.new("RGB", (600, 600))
    img.putdata([tuple(random.randrange(256) for _ in range(3)) for _ in range(600 * 600)])
    fig = figura_de(img)
    plano = planejar(fig, 40)
    saida = tmp_path / "foto.pdf"
    gerar_pdf(fig, plano, "Foto", str(saida), dpi=150)
    assert paginas_pdf(saida) == 1 + len(plano.ordem)
    assert b"/DCTDecode" in saida.read_bytes()


def test_gerar_pdf_cancelado_nao_grava(tmp_path):
    fig = figura_de(Image.new("RGB", (500, 500), "black"))
    plano = planejar(fig, 60)
    saida = tmp_path / "cancelado.pdf"
    with pytest.raises(Cancelado):
        gerar_pdf(fig, plano, "X", str(saida), cancelado=lambda: True)
    assert not saida.exists()


def test_pdf_vetorial_renderiza_na_resolucao_final(tmp_path):
    origem = tmp_path / "vetor.pdf"
    c = canvas.Canvas(str(origem), pagesize=(200, 100))
    c.setFillColorRGB(0, 0, 0)
    c.rect(100, 0, 100, 100, stroke=0, fill=1)  # metade direita preta
    c.save()

    fonte = carregar(str(origem))
    assert fonte.pdf == str(origem)
    fig = preparar_figura(fonte, mascara_desenho(fonte.imagem), recortar=False)
    with _Recortador(fig) as rec:
        esquerda = rec((0, 0, 0.5, 1), (1000, 1000))
        direita = rec((0.5, 0, 1, 1), (1000, 1000))
    assert esquerda.size == direita.size == (1000, 1000)
    assert esquerda.getpixel((500, 500)) == (255, 255, 255)
    assert direita.getpixel((500, 500)) == (0, 0, 0)

    plano = planejar(fig, 100, "largura")
    assert px_por_mm(fig, plano, 300) == pytest.approx(300 / 25.4)  # vetor: sem limite de ampliação
    saida = tmp_path / "painel.pdf"
    gerar_pdf(fig, plano, "Vetor", str(saida), dpi=150)
    assert paginas_pdf(saida) == 1 + len(plano.ordem)


def test_nome_arquivo_seguro():
    assert nome_arquivo_seguro("Parte 1/2: dragão?") == "Parte 1-2- dragão"
    assert nome_arquivo_seguro("  ///  ") == "Painel"
