#!/usr/bin/env python3
"""Painel A4 — amplia uma imagem para um tamanho real e divide em folhas A4 para emendar.

Instalar:  pip3 install PySide6 reportlab pillow pypdfium2
Rodar:     python3 painel_a4_app.py
"""
import sys, io, os, math
from collections import deque

from PIL import Image, ImageOps
from reportlab.pdfgen import canvas
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

Image.MAX_IMAGE_PIXELS = None

# ───────────────────────────── núcleo (mesma lógica da skill) ─────────────────────────────

G = 10        # aba de colagem (mm)
LIM = 200     # pixel mais escuro que isso = desenho
MIN_PX = 10   # menos pixels de desenho que isso = folha em branco
# papéis (largura x altura em mm, em pé)
PAPEIS = {'A4': (210, 297), 'A3': (297, 420), 'A5': (148, 210), 'Carta': (216, 279),
          'Ofício': (216, 330), 'Legal': (216, 356), 'Tabloide': (279, 432)}
# espaço da folha que não recebe imagem: aba de colagem + margens da impressora (laterais)
# e cabeçalho/rodapé com textos (altura)
SOBRA_L, SOBRA_A = 40, 47


def opcoes_papel(papel='A4', orientacao='auto'):
    """Devolve {nome: (larg. folha, alt. folha, larg. máx. imagem, alt. máx. imagem)} em mm."""
    PW, PH = PAPEIS[papel]
    op = {'retrato': (PW, PH, PW - SOBRA_L, PH - SOBRA_A),
          'paisagem': (PH, PW, PH - SOBRA_L, PW - SOBRA_A)}
    return op if orientacao == 'auto' else {orientacao: op[orientacao]}

# fonte com acentos e ✂ (macOS, Linux); se não achar, usa Helvetica sem a tesoura
FONTE, TESOURA = 'Helvetica-Bold', False
for caminho in ['/System/Library/Fonts/Supplemental/Arial Unicode.ttf', '/Library/Fonts/Arial Unicode.ttf',
                '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
                '/System/Library/Fonts/Supplemental/Arial Bold.ttf']:
    if os.path.exists(caminho):
        try:
            f = TTFont('PainelFonte', caminho)
            pdfmetrics.registerFont(f)
            FONTE = 'PainelFonte'
            TESOURA = 0x2702 in getattr(f.face, 'charToGlyph', {})
            break
        except Exception:
            pass


def carregar(caminho):
    """Abre imagem ou a 1ª página de um PDF e devolve uma imagem RGB com fundo branco."""
    if caminho.lower().endswith('.pdf'):
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(caminho)
        img = doc[0].render(scale=200/72).to_pil().convert('RGB')
        return img, len(doc)
    img = ImageOps.exif_transpose(Image.open(caminho))
    if img.mode in ('RGBA', 'LA', 'P'):
        img = img.convert('RGBA')
        fundo = Image.new('RGB', img.size, 'white')
        fundo.paste(img, mask=img.split()[-1])
        return fundo, 1
    return img.convert('RGB'), 1


def recortar_figura(img):
    """Recorta as margens brancas em volta do desenho."""
    mask = img.convert('L').point(lambda v: 255 if v < LIM else 0)
    box = mask.getbbox()
    return img.crop(box) if box else img


def _vizinhos(r, k, R, C):
    for dr, dk in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        if 0 <= r + dr < R and 0 <= k + dk < C:
            yield (r + dr, k + dk)


def _componentes(cel, R, C):
    resto = set(cel); comps = []
    while resto:
        ini = resto.pop(); comp = {ini}; q = deque([ini])
        while q:
            for nb in _vizinhos(*q.popleft(), R, C):
                if nb in resto:
                    resto.discard(nb); comp.add(nb); q.append(nb)
        comps.append(comp)
    return comps


def _conectar(manter, R, C):
    """Se as folhas com desenho ficarem soltas, devolve as folhas em branco do caminho mais curto."""
    manter = set(manter)
    while True:
        comps = _componentes(manter, R, C)
        if len(comps) <= 1:
            return manter
        ini = comps[0]; outras = manter - ini
        ant = {c: None for c in ini}; q = deque(ini); fim = None
        while q:
            cur = q.popleft()
            if cur in outras:
                fim = cur; break
            for nb in _vizinhos(*cur, R, C):
                if nb not in ant:
                    ant[nb] = cur; q.append(nb)
        c_ = ant[fim]
        while c_ not in ini:
            manter.add(c_); c_ = ant[c_]


def planejar(fig, medida_cm, eixo='altura', pular_brancas=True, papel='A4', orientacao='auto'):
    ratio = fig.width / fig.height
    if eixo == 'altura':
        H = medida_cm * 10; W = H * ratio
    else:
        W = medida_cm * 10; H = W / ratio
    cinza = fig.convert('L'); fpx = fig.height / H
    melhor = None
    for nome, (PW, PH, mw, mh) in opcoes_papel(papel, orientacao).items():
        C = math.ceil(W / mw); R = math.ceil(H / mh)
        tw, th = W / C, H / R
        manter = set()
        for r in range(R):
            for k in range(C):
                box = tuple(int(round(v)) for v in (k*tw*fpx, r*th*fpx, (k+1)*tw*fpx, (r+1)*th*fpx))
                if not pular_brancas or sum(cinza.crop(box).histogram()[:LIM]) >= MIN_PX:
                    manter.add((r, k))
        manter = _conectar(manter, R, C)
        chave = (len(manter), C * R)
        if melhor is None or chave < melhor['chave']:
            melhor = dict(chave=chave, ori=nome, papel=papel, cols=C, rows=R, PW=PW, PH=PH, W=W, H=H,
                          tw=tw, th=th, manter=manter)
    melhor['ordem'] = [(r, k) for r in range(melhor['rows']) for k in range(melhor['cols'])
                       if (r, k) in melhor['manter']]
    return melhor


def gerar_pdf(fig, p, titulo, saida, progresso=None):
    W, H, tw, th = p['W'], p['H'], p['tw'], p['th']
    PW, PH, ROWS, COLS, MANTER, ordem = p['PW'], p['PH'], p['rows'], p['cols'], p['manter'], p['ordem']
    alvo = 200 / 25.4
    big = fig
    if fig.height / H < alvo:
        s = min(3, alvo / (fig.height / H))
        big = fig.resize((int(fig.width * s), int(fig.height * s)), Image.LANCZOS)
    pxmm = big.height / H
    ox = (PW - tw - G) / 2; oy = (PH - th + G) / 2

    c = canvas.Canvas(saida, pagesize=(PW*mm, PH*mm)); c.setTitle(titulo)

    def caber(txt, tam, largura_mm):
        # diminui a letra se o texto não couber na largura (papéis pequenos, como A5)
        w = pdfmetrics.stringWidth(txt, FONTE, tam)
        return tam if w <= largura_mm*mm else max(5, tam * largura_mm*mm / w)
    # página 1: mapa de montagem
    c.setFont(FONTE, 16); c.drawString(20*mm, (PH-22)*mm, titulo)
    vazias = ROWS * COLS - len(MANTER)
    if vazias:
        c.setFont(FONTE, 8); c.setFillColorRGB(.45, .45, .45)
        c.drawString(20*mm, (PH-29)*mm, 'Quadros cinza tracejados ficam em branco e não foram impressos (%d).' % vazias)
    gs = min((PW-40)/W, (PH-60)/H); mw_, mh_ = W*gs, H*gs; mx = (PW-mw_)/2; my = 20
    prev = fig.copy(); prev.thumbnail((1200, 1200))
    c.drawImage(ImageReader(prev), mx*mm, my*mm, mw_*mm, mh_*mm)
    c.setLineWidth(.8)
    for r in range(ROWS):
        for k in range(COLS):
            if (r, k) in MANTER:
                continue
            x = mx + k*tw*gs; y = my + mh_ - (r+1)*th*gs
            c.setStrokeColorRGB(.6, .6, .6); c.setDash(2, 2)
            c.rect(x*mm, y*mm, tw*gs*mm, th*gs*mm); c.setDash()
    c.setStrokeColorRGB(.85, .1, .1); c.setFillColorRGB(.85, .1, .1); c.setFont(FONTE, 9)
    for (r, k) in ordem:
        x = mx + k*tw*gs; y = my + mh_ - (r+1)*th*gs
        c.rect(x*mm, y*mm, tw*gs*mm, th*gs*mm)
        c.drawString((x+1.5)*mm, (y+th*gs-4.5)*mm, 'L%dC%d' % (r+1, k+1))
    c.showPage()

    msg = '✂  RECORTE NESTA LINHA  ✂' if TESOURA else '>>  RECORTE NESTA LINHA  <<'
    for n, (r, k) in enumerate(ordem, 1):
        box = tuple(int(round(v)) for v in (k*tw*pxmm, r*th*pxmm, (k+1)*tw*pxmm, (r+1)*th*pxmm))
        buf = io.BytesIO(); big.crop(box).save(buf, 'PNG'); buf.seek(0)
        cut_top = (r-1, k) in MANTER; cut_left = (r, k-1) in MANTER
        glue_r = (r, k+1) in MANTER; glue_b = (r+1, k) in MANTER
        c.setFillColorRGB(.9, .9, .9)
        if glue_r:
            c.rect((ox+tw)*mm, (oy-(G if glue_b else 0))*mm, G*mm, (th+(G if glue_b else 0))*mm, stroke=0, fill=1)
        if glue_b:
            c.rect(ox*mm, (oy-G)*mm, tw*mm, G*mm, stroke=0, fill=1)
        c.drawImage(ImageReader(buf), ox*mm, oy*mm, tw*mm, th*mm)
        c.setStrokeColorRGB(.85, .1, .1); c.setLineWidth(.6); c.setDash(3, 2)
        if cut_top:
            c.line((ox-6)*mm, (oy+th)*mm, (ox+tw+6)*mm, (oy+th)*mm)
        if cut_left:
            c.line(ox*mm, (oy-6)*mm, ox*mm, (oy+th+6)*mm)
        c.setDash()
        larg = tw + G
        cab = 'L%dC%d  (linha %d de %d, coluna %d de %d)  —  folha %d de %d' % (r+1, k+1, r+1, ROWS, k+1, COLS, n, len(ordem))
        c.setFillColorRGB(0, 0, 0); c.setFont(FONTE, caber(cab, 11, larg))
        c.drawString(ox*mm, (oy+th+9)*mm, cab)
        rod = 'Papel %s, imprimir em 100%% (tamanho real). Parte: %.1f x %.1f cm. Régua:' % (p.get('papel', 'A4'), tw/10, th/10)
        tam = caber(rod, 7.5, larg); c.setFont(FONTE, tam)
        c.drawString(ox*mm, (oy-G-6)*mm, rod)
        fim_txt = ox + pdfmetrics.stringWidth(rod, FONTE, tam)/mm + 3
        if fim_txt + 60 <= ox + larg:
            bx = fim_txt; by = oy - G - 7      # régua na mesma linha
        else:
            bx = ox; by = oy - G - 13           # régua na linha de baixo
        c.setFont(FONTE, 7.5)
        c.setLineWidth(.6); c.line(bx*mm, by*mm, (bx+50)*mm, by*mm)
        for i in range(6):
            c.line((bx+i*10)*mm, by*mm, (bx+i*10)*mm, (by+(2.5 if i % 5 else 3.5))*mm)
        c.drawString((bx+51.5)*mm, (by-.5)*mm, '5 cm')
        c.setFillColorRGB(.8, .1, .1); c.setFont(FONTE, 8)
        if cut_top:
            c.drawCentredString((ox+tw/2)*mm, (oy+th+2.5)*mm, msg)
        if cut_left:
            c.saveState(); c.translate((ox-3)*mm, (oy+th/2)*mm); c.rotate(90)
            c.drawCentredString(0, 0, msg); c.restoreState()
        c.setFillColorRGB(.35, .35, .35); c.setFont(FONTE, 7)
        if glue_r:
            c.saveState(); c.translate((ox+tw+G/2+1)*mm, (oy+th/2)*mm); c.rotate(-90)
            c.drawCentredString(0, 0, 'ABA DE COLAGEM — não recorte (fica sob a folha L%dC%d)' % (r+1, k+2))
            c.restoreState()
        if glue_b:
            aba = 'ABA DE COLAGEM — não recorte (fica sob a folha L%dC%d)' % (r+2, k+1)
            c.setFont(FONTE, caber(aba, 7, tw - 4))
            c.drawCentredString((ox+tw/2)*mm, (oy-G/2-1)*mm, aba)
        c.showPage()
        if progresso:
            progresso(n, len(ordem))
    c.save()


# ───────────────────────────── interface ─────────────────────────────

from PySide6.QtCore import Qt, QThread, Signal, QRectF, QTimer, QLocale
from PySide6.QtGui import (QImage, QPainter, QColor, QPen, QBrush, QFont, QLinearGradient,
                           QPainterPath)
from PySide6.QtWidgets import (QApplication, QWidget, QMainWindow, QVBoxLayout, QHBoxLayout,
                               QLabel, QPushButton, QLineEdit, QDoubleSpinBox, QCheckBox,
                               QFileDialog, QMessageBox, QProgressBar, QButtonGroup, QFrame,
                               QSizePolicy, QGridLayout)

ROSA, LARANJA, ROXO, CIANO, LIMA, AMARELO = '#FF2E88', '#FF8A00', '#7B2FF7', '#00C2FF', '#3DDC84', '#FFD400'
CORES_FOLHAS = [ROSA, LARANJA, ROXO, CIANO, LIMA, AMARELO]

QSS = f"""
QMainWindow, #fundo {{ background: #FFF4FB; }}
QLabel {{ color: #2B1150; }}
#cartao {{ background: white; border-radius: 22px; border: 3px solid #F3D6FF; }}
#secao {{ color: {ROXO}; font-size: 13px; font-weight: 800; letter-spacing: 1px; }}
QLineEdit, QDoubleSpinBox {{
  background: #FFF8E6; border: 2px solid {AMARELO}; border-radius: 12px;
  padding: 8px 10px; font-size: 15px; color: #2B1150; font-weight: 600; }}
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0px; border: none; }}
QLineEdit:focus, QDoubleSpinBox:focus {{ border: 2px solid {LARANJA}; }}
QPushButton#abrir {{
  background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {CIANO}, stop:1 {ROXO});
  color: white; border: none; border-radius: 16px; padding: 14px; font-size: 16px; font-weight: 800; }}
QPushButton#abrir:hover {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #33D0FF, stop:1 #9452FF); }}
QPushButton#gerar {{
  background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {ROSA}, stop:1 {LARANJA});
  color: white; border: none; border-radius: 18px; padding: 18px; font-size: 19px; font-weight: 900; }}
QPushButton#gerar:hover {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #FF5AA2, stop:1 #FFA533); }}
QPushButton#gerar:disabled {{ background: #E9DDF2; color: #A992BF; }}
QPushButton#eixo {{
  background: #F1E6FF; color: {ROXO}; border: none; border-radius: 12px; padding: 10px; font-size: 14px; font-weight: 800; }}
QPushButton#eixo:checked {{ background: {ROXO}; color: white; }}
QPushButton#papel, QPushButton#orient {{
  background: #FFF0F7; color: {ROSA}; border: 2px solid #FFD0E6; border-radius: 11px;
  padding: 7px 4px; font-size: 13px; font-weight: 800; }}
QPushButton#orient {{ background: #FFF4E5; color: {LARANJA}; border-color: #FFDDB0; }}
QPushButton#papel:checked {{ background: {ROSA}; color: white; border-color: {ROSA}; }}
QPushButton#orient:checked {{ background: {LARANJA}; color: white; border-color: {LARANJA}; }}
QCheckBox {{ color: #2B1150; font-size: 14px; font-weight: 600; spacing: 10px; }}
QCheckBox::indicator {{ width: 22px; height: 22px; border-radius: 7px; border: 2px solid {LIMA}; background: white; }}
QCheckBox::indicator:checked {{ background: {LIMA}; image: none; }}
QProgressBar {{ background: #F1E6FF; border: none; border-radius: 8px; height: 16px; text-align: center;
  color: #2B1150; font-weight: 700; }}
QProgressBar::chunk {{ border-radius: 8px;
  background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {LIMA}, stop:1 {CIANO}); }}
"""


def pil_para_qimage(img):
    img = img.convert('RGBA')
    return QImage(img.tobytes('raw', 'RGBA'), img.width, img.height, img.width * 4,
                  QImage.Format_RGBA8888).copy()


class Cabecalho(QWidget):
    def __init__(self):
        super().__init__(); self.setFixedHeight(92)

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        g = QLinearGradient(0, 0, self.width(), 0)
        g.setColorAt(0, QColor(ROXO)); g.setColorAt(.5, QColor(ROSA)); g.setColorAt(1, QColor(LARANJA))
        p.fillRect(self.rect(), g)
        # confetes
        for i, (x, y, r, cor) in enumerate([(.62, .25, 9, AMARELO), (.70, .70, 6, CIANO), (.78, .30, 5, LIMA),
                                            (.86, .62, 10, AMARELO), (.93, .28, 7, 'white'), (.55, .72, 5, CIANO)]):
            p.setBrush(QColor(cor)); p.setPen(Qt.NoPen)
            p.drawEllipse(QRectF(x*self.width()-r, y*self.height()-r, 2*r, 2*r))
        # mini folhas
        for i in range(4):
            p.setBrush(QColor(255, 255, 255, 235)); p.setPen(QPen(QColor(CORES_FOLHAS[i]), 3))
            p.drawRoundedRect(QRectF(24 + (i % 2)*26, 16 + (i // 2)*32, 24, 30), 4, 4)
        p.setPen(QColor('white'))
        f = QFont(); f.setPointSize(26); f.setWeight(QFont.Black); p.setFont(f)
        p.drawText(QRectF(96, 0, 600, self.height()), Qt.AlignLeft | Qt.AlignVCenter, 'Painel A4')


class Previa(QWidget):
    abrir = Signal()

    def __init__(self):
        super().__init__()
        self.qimg = None; self.plano = None
        self.setMinimumSize(460, 460)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.PointingHandCursor)

    def definir(self, img, plano):
        if img is not None:
            t = img.copy(); t.thumbnail((1600, 1600)); self.qimg = pil_para_qimage(t)
        self.plano = plano; self.update()

    def mousePressEvent(self, e):
        if self.qimg is None:
            self.abrir.emit()

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
        area = QRectF(self.rect()).adjusted(18, 18, -18, -18)
        if self.qimg is None:
            p.setPen(QPen(QColor(ROSA), 4, Qt.DashLine)); p.setBrush(QColor('#FFF0F7'))
            p.drawRoundedRect(area, 26, 26)
            cx, cy = area.center().x(), area.center().y()
            for i, cor in enumerate([CIANO, LIMA, AMARELO, LARANJA]):
                p.setBrush(QColor(cor)); p.setPen(Qt.NoPen)
                p.drawRoundedRect(QRectF(cx - 62 + (i % 2)*64, cy - 120 + (i // 2)*78, 58, 72), 10, 10)
            p.setPen(QColor(ROXO)); f = QFont(); f.setPointSize(20); f.setWeight(QFont.Black); p.setFont(f)
            p.drawText(QRectF(area.left(), cy + 50, area.width(), 34), Qt.AlignCenter, 'Arraste uma imagem aqui')
            f.setPointSize(14); f.setWeight(QFont.DemiBold); p.setFont(f); p.setPen(QColor('#8A5BB8'))
            p.drawText(QRectF(area.left(), cy + 88, area.width(), 28), Qt.AlignCenter,
                       'ou clique para escolher  •  PNG, JPG, WEBP ou PDF')
            return
        # cartão de fundo
        p.setPen(Qt.NoPen); p.setBrush(QColor('white')); p.drawRoundedRect(area, 22, 22)
        area = area.adjusted(26, 26, -26, -26)
        iw, ih = self.qimg.width(), self.qimg.height()
        s = min(area.width() / iw, area.height() / ih)
        alvo = QRectF(area.center().x() - iw*s/2, area.center().y() - ih*s/2, iw*s, ih*s)
        p.drawImage(alvo, self.qimg)
        pl = self.plano
        if not pl:
            return
        cw, ch = alvo.width() / pl['cols'], alvo.height() / pl['rows']
        f = QFont(); f.setPointSize(max(7, min(12, int(min(cw, ch) / 5)))); f.setWeight(QFont.Black); p.setFont(f)
        for r in range(pl['rows']):
            for k in range(pl['cols']):
                q = QRectF(alvo.left() + k*cw, alvo.top() + r*ch, cw, ch)
                if (r, k) in pl['manter']:
                    cor = QColor(CORES_FOLHAS[(r + k) % len(CORES_FOLHAS)])
                    fundo = QColor(cor); fundo.setAlpha(28)
                    p.setBrush(fundo); p.setPen(QPen(cor, 2.5)); p.drawRect(q)
                    if min(cw, ch) > 26:
                        etiqueta = QRectF(q.left() + 4, q.top() + 4, min(cw - 8, 58), min(ch - 8, 20))
                        p.setBrush(cor); p.setPen(Qt.NoPen); p.drawRoundedRect(etiqueta, 6, 6)
                        p.setPen(QColor('white')); p.drawText(etiqueta, Qt.AlignCenter, 'L%dC%d' % (r+1, k+1))
                else:
                    p.setBrush(QBrush(QColor(170, 150, 190, 110), Qt.BDiagPattern))
                    p.setPen(QPen(QColor('#B9A6CC'), 1.5, Qt.DashLine)); p.drawRect(q)


class Chip(QFrame):
    def __init__(self, titulo, cor):
        super().__init__()
        self.setStyleSheet(f'QFrame {{ background: {cor}; border-radius: 16px; }} QLabel {{ color: white; background: transparent; }}')
        lay = QVBoxLayout(self); lay.setContentsMargins(14, 10, 14, 10); lay.setSpacing(0)
        t = QLabel(titulo.upper()); t.setStyleSheet('font-size: 11px; font-weight: 800; letter-spacing: 1px; color: rgba(255,255,255,0.85);')
        self.valor = QLabel('—'); self.valor.setStyleSheet('font-size: 20px; font-weight: 900;')
        lay.addWidget(t); lay.addWidget(self.valor)

    def set(self, txt):
        self.valor.setText(txt)


class Gerador(QThread):
    progresso = Signal(int, int); pronto = Signal(str); erro = Signal(str)

    def __init__(self, fig, plano, titulo, saida):
        super().__init__(); self.args = (fig, plano, titulo, saida)

    def run(self):
        try:
            gerar_pdf(*self.args, progresso=lambda n, t: self.progresso.emit(n, t))
            self.pronto.emit(self.args[3])
        except Exception as ex:
            self.erro.emit(str(ex))


class Janela(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Painel A4'); self.resize(1180, 840); self.setAcceptDrops(True)
        self.original = None; self.fig = None; self.plano = None; self.caminho = None; self.thread = None
        self.timer = QTimer(self, singleShot=True, interval=250, timeout=self.recalcular)

        fundo = QWidget(objectName='fundo'); self.setCentralWidget(fundo)
        raiz = QVBoxLayout(fundo); raiz.setContentsMargins(0, 0, 0, 0); raiz.setSpacing(0)
        raiz.addWidget(Cabecalho())

        corpo = QHBoxLayout(); corpo.setContentsMargins(22, 22, 22, 22); corpo.setSpacing(22)
        raiz.addLayout(corpo, 1)

        # painel de controles
        cartao = QFrame(objectName='cartao'); cartao.setFixedWidth(360)
        col = QVBoxLayout(cartao); col.setContentsMargins(22, 20, 22, 20); col.setSpacing(9)

        self.bt_abrir = QPushButton('📂  Abrir imagem', objectName='abrir'); self.bt_abrir.clicked.connect(self.escolher)
        self.lb_arquivo = QLabel('Nenhuma imagem aberta'); self.lb_arquivo.setWordWrap(True)
        self.lb_arquivo.setStyleSheet('color:#8A5BB8; font-size:12px;')
        col.addWidget(self.bt_abrir); col.addWidget(self.lb_arquivo)

        col.addWidget(self._secao('TÍTULO'))
        self.ed_titulo = QLineEdit('Painel'); col.addWidget(self.ed_titulo)

        col.addWidget(self._secao('TAMANHO DO PAINEL MONTADO'))
        eixos = QHBoxLayout(); self.grupo = QButtonGroup(self)
        self.bt_alt = QPushButton('↕  Altura', objectName='eixo', checkable=True, checked=True)
        self.bt_lar = QPushButton('↔  Largura', objectName='eixo', checkable=True)
        for b in (self.bt_alt, self.bt_lar):
            self.grupo.addButton(b); eixos.addWidget(b); b.toggled.connect(self.agendar)
        col.addLayout(eixos)
        self.sp_medida = QDoubleSpinBox(decimals=1, minimum=10, maximum=2000, value=100, suffix=' cm', singleStep=5)
        self.sp_medida.setLocale(QLocale(QLocale.Portuguese, QLocale.Brazil))
        self.sp_medida.valueChanged.connect(self.agendar); col.addWidget(self.sp_medida)
        atalhos = QHBoxLayout()
        for v, cor in ((50, CIANO), (100, LIMA), (150, LARANJA), (200, ROSA)):
            b = QPushButton(f'{v/100:g} m'.replace('.', ','))
            b.setStyleSheet(f'QPushButton {{ background:{cor}; color:white; border:none; border-radius:10px; padding:7px; font-weight:800; }}')
            b.clicked.connect(lambda _=False, v=v: self.sp_medida.setValue(v)); atalhos.addWidget(b)
        col.addLayout(atalhos)

        col.addWidget(self._secao('PAPEL'))
        grade = QGridLayout(); grade.setSpacing(6); self.grupo_papel = QButtonGroup(self)
        self.bt_papel = {}
        for i, nome in enumerate(PAPEIS):
            w_, h_ = PAPEIS[nome]
            b = QPushButton(nome, objectName='papel', checkable=True, checked=(nome == 'A4'))
            b.setToolTip(f'{w_} × {h_} mm'); b.setCursor(Qt.PointingHandCursor)
            self.grupo_papel.addButton(b); self.bt_papel[nome] = b
            b.toggled.connect(self.agendar); grade.addWidget(b, i // 4, i % 4)
        col.addLayout(grade)
        self.lb_papel = QLabel(); self.lb_papel.setStyleSheet('color:#8A5BB8; font-size:12px;')
        col.addWidget(self.lb_papel)
        orients = QHBoxLayout(); orients.setSpacing(6); self.grupo_orient = QButtonGroup(self)
        self.bt_orient = {}
        for chave, txt in (('auto', '✨ Automática'), ('retrato', 'Em pé'), ('paisagem', 'Deitada')):
            b = QPushButton(txt, objectName='orient', checkable=True, checked=(chave == 'auto'))
            b.setCursor(Qt.PointingHandCursor)
            self.grupo_orient.addButton(b); self.bt_orient[chave] = b
            b.toggled.connect(self.agendar); orients.addWidget(b)
        col.addLayout(orients)

        col.addWidget(self._secao('OPÇÕES'))
        self.ck_recortar = QCheckBox('Cortar margens brancas da imagem', checked=True)
        self.ck_pular = QCheckBox('Pular folhas em branco', checked=True)
        self.ck_recortar.toggled.connect(self.aplicar_recorte); self.ck_pular.toggled.connect(self.agendar)
        col.addWidget(self.ck_recortar); col.addWidget(self.ck_pular)

        col.addStretch(1)
        self.barra = QProgressBar(); self.barra.hide(); col.addWidget(self.barra)
        self.bt_gerar = QPushButton('✨  Gerar PDF', objectName='gerar', enabled=False)
        self.bt_gerar.clicked.connect(self.gerar); col.addWidget(self.bt_gerar)
        corpo.addWidget(cartao)

        # lado direito: chips + prévia
        dir_ = QVBoxLayout(); dir_.setSpacing(14)
        chips = QGridLayout(); chips.setSpacing(12)
        self.ch_tam = Chip('Tamanho final', ROXO); self.ch_folhas = Chip('Folhas a imprimir', ROSA)
        self.ch_pul = Chip('Em branco puladas', CIANO); self.ch_ori = Chip('Folha', LARANJA)
        for i, c_ in enumerate((self.ch_tam, self.ch_folhas, self.ch_pul, self.ch_ori)):
            chips.addWidget(c_, 0, i)
        dir_.addLayout(chips)
        self.previa = Previa(); self.previa.abrir.connect(self.escolher)
        dir_.addWidget(self.previa, 1)
        corpo.addLayout(dir_, 1)
        self.mostrar_papel()

    def papel_atual(self):
        return next(k for k, b in self.bt_papel.items() if b.isChecked())

    def mostrar_papel(self):
        w_, h_ = PAPEIS[self.papel_atual()]
        self.lb_papel.setText(f'{self.papel_atual()}: {w_/10:g} × {h_/10:g} cm'.replace('.', ','))

    def _secao(self, txt):
        l = QLabel(txt, objectName='secao'); l.setContentsMargins(0, 8, 0, 0); return l

    # arrastar e soltar
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = e.mimeData().urls()
        if urls:
            self.abrir_arquivo(urls[0].toLocalFile())

    def escolher(self):
        cam, _ = QFileDialog.getOpenFileName(self, 'Escolher imagem', '',
                                             'Imagens e PDF (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.gif *.pdf)')
        if cam:
            self.abrir_arquivo(cam)

    def abrir_arquivo(self, cam):
        try:
            img, paginas = carregar(cam)
        except Exception as ex:
            QMessageBox.warning(self, 'Painel A4', f'Não consegui abrir esse arquivo.\n\n{ex}'); return
        self.caminho = cam; self.original = img
        nome = os.path.basename(cam)
        self.lb_arquivo.setText(f'{nome}  •  {img.width} × {img.height} px' +
                                (f'  •  usando a página 1 de {paginas}' if paginas > 1 else ''))
        self.ed_titulo.setText(os.path.splitext(nome)[0])
        self.aplicar_recorte()

    def aplicar_recorte(self):
        if self.original is None:
            return
        self.fig = recortar_figura(self.original) if self.ck_recortar.isChecked() else self.original
        self.previa.definir(self.fig, None); self.recalcular()

    def agendar(self, *_):
        self.mostrar_papel(); self.timer.start()

    def recalcular(self):
        if self.fig is None:
            return
        eixo = 'altura' if self.bt_alt.isChecked() else 'largura'
        papel = self.papel_atual(); orient = next(k for k, b in self.bt_orient.items() if b.isChecked())
        self.plano = planejar(self.fig, self.sp_medida.value(), eixo, self.ck_pular.isChecked(), papel, orient)
        p = self.plano; tot = p['rows'] * p['cols']
        self.ch_tam.set(f"{p['W']/10:.0f} × {p['H']/10:.0f} cm".replace('.', ','))
        self.ch_folhas.set(f"{len(p['ordem'])} de {tot}")
        self.ch_pul.set(f"{tot - len(p['ordem'])}")
        self.ch_ori.set(f"{p['papel']} {'em pé' if p['ori'] == 'retrato' else 'deitada'}")
        self.previa.definir(None, p); self.bt_gerar.setEnabled(True)

    def gerar(self):
        if self.plano is None:
            return
        sugestao = os.path.join(os.path.dirname(self.caminho or ''),
                                f"{self.ed_titulo.text().strip() or 'Painel'} - painel {self.papel_atual()}.pdf")
        saida, _ = QFileDialog.getSaveFileName(self, 'Salvar PDF', sugestao, 'PDF (*.pdf)')
        if not saida:
            return
        if not saida.lower().endswith('.pdf'):
            saida += '.pdf'
        self.bt_gerar.setEnabled(False); self.barra.setValue(0); self.barra.show()
        self.thread = Gerador(self.fig, self.plano, self.ed_titulo.text().strip() or 'Painel', saida)
        self.thread.progresso.connect(lambda n, t: (self.barra.setMaximum(t), self.barra.setValue(n),
                                                     self.barra.setFormat(f'Folha {n} de {t}')))
        self.thread.pronto.connect(self.terminou); self.thread.erro.connect(self.falhou)
        self.thread.start()

    def terminou(self, saida):
        self.barra.hide(); self.bt_gerar.setEnabled(True)
        caixa = QMessageBox(self); caixa.setWindowTitle('Painel A4'); caixa.setIcon(QMessageBox.Information)
        caixa.setText('PDF pronto! 🎉')
        caixa.setInformativeText('Imprima em 100% / "Tamanho real" (desligue "Ajustar à página") '
                                 'e confira a régua de 5 cm numa folha antes de imprimir tudo.')
        abrir = caixa.addButton('Abrir PDF', QMessageBox.AcceptRole); caixa.addButton('OK', QMessageBox.RejectRole)
        caixa.exec()
        if caixa.clickedButton() is abrir:
            from PySide6.QtGui import QDesktopServices
            from PySide6.QtCore import QUrl
            QDesktopServices.openUrl(QUrl.fromLocalFile(saida))

    def falhou(self, msg):
        self.barra.hide(); self.bt_gerar.setEnabled(True)
        QMessageBox.critical(self, 'Painel A4', f'Deu erro ao gerar o PDF:\n\n{msg}')


if __name__ == '__main__':
    app = QApplication(sys.argv)
    app.setApplicationName('Painel A4')
    app.setStyleSheet(QSS)
    j = Janela(); j.show()
    if len(sys.argv) > 1:
        j.abrir_arquivo(sys.argv[1])
    sys.exit(app.exec())
