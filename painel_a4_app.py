#!/usr/bin/env python3
"""Painel A4 — amplia uma imagem para um tamanho real e divide em folhas A4 para emendar.

Instalar:  pip3 install -r requirements.txt
Rodar:     python3 painel_a4_app.py [imagem]
"""

import os
import sys

from PySide6.QtCore import QLocale, QRectF, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFont, QImage, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from nucleo import (
    DPI_PADRAO,
    PAPEIS,
    Cancelado,
    carregar,
    gerar_pdf,
    mascara_desenho,
    nome_arquivo_seguro,
    planejar,
    preparar_figura,
)

ROSA, LARANJA, ROXO, CIANO, LIMA, AMARELO = "#FF2E88", "#FF8A00", "#7B2FF7", "#00C2FF", "#3DDC84", "#FFD400"
CORES_FOLHAS = [ROSA, LARANJA, ROXO, CIANO, LIMA, AMARELO]
QUALIDADES = ((150, "Rascunho"), (200, "Normal"), (300, "Alta"))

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
QPushButton#papel, QPushButton#orient, QPushButton#qualidade {{
  background: #FFF0F7; color: {ROSA}; border: 2px solid #FFD0E6; border-radius: 11px;
  padding: 7px 4px; font-size: 13px; font-weight: 800; }}
QPushButton#orient {{ background: #FFF4E5; color: {LARANJA}; border-color: #FFDDB0; }}
QPushButton#qualidade {{ background: #E9F9FF; color: #0090C0; border-color: #B8ECFF; }}
QPushButton#papel:checked {{ background: {ROSA}; color: white; border-color: {ROSA}; }}
QPushButton#orient:checked {{ background: {LARANJA}; color: white; border-color: {LARANJA}; }}
QPushButton#qualidade:checked {{ background: {CIANO}; color: white; border-color: {CIANO}; }}
QCheckBox {{ color: #2B1150; font-size: 14px; font-weight: 600; spacing: 10px; }}
QCheckBox::indicator {{ width: 22px; height: 22px; border-radius: 7px; border: 2px solid {LIMA}; background: white; }}
QCheckBox::indicator:checked {{ background: {LIMA}; image: none; }}
QProgressBar {{ background: #F1E6FF; border: none; border-radius: 8px; height: 16px; text-align: center;
  color: #2B1150; font-weight: 700; }}
QProgressBar::chunk {{ border-radius: 8px;
  background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {LIMA}, stop:1 {CIANO}); }}
"""


def pil_para_qimage(img):
    img = img.convert("RGBA")
    return QImage(
        img.tobytes("raw", "RGBA"), img.width, img.height, img.width * 4, QImage.Format_RGBA8888
    ).copy()


class Cabecalho(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(92)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        g = QLinearGradient(0, 0, self.width(), 0)
        g.setColorAt(0, QColor(ROXO))
        g.setColorAt(0.5, QColor(ROSA))
        g.setColorAt(1, QColor(LARANJA))
        p.fillRect(self.rect(), g)
        # confetes
        confetes = [
            (0.62, 0.25, 9, AMARELO),
            (0.70, 0.70, 6, CIANO),
            (0.78, 0.30, 5, LIMA),
            (0.86, 0.62, 10, AMARELO),
            (0.93, 0.28, 7, "white"),
            (0.55, 0.72, 5, CIANO),
        ]
        p.setPen(Qt.NoPen)
        for x, y, r, cor in confetes:
            p.setBrush(QColor(cor))
            p.drawEllipse(QRectF(x * self.width() - r, y * self.height() - r, 2 * r, 2 * r))
        # mini folhas
        for i in range(4):
            p.setBrush(QColor(255, 255, 255, 235))
            p.setPen(QPen(QColor(CORES_FOLHAS[i]), 3))
            p.drawRoundedRect(QRectF(24 + (i % 2) * 26, 16 + (i // 2) * 32, 24, 30), 4, 4)
        p.setPen(QColor("white"))
        f = QFont()
        f.setPointSize(26)
        f.setWeight(QFont.Black)
        p.setFont(f)
        p.drawText(QRectF(96, 0, 600, self.height()), Qt.AlignLeft | Qt.AlignVCenter, "Painel A4")


class Previa(QWidget):
    abrir = Signal()

    def __init__(self):
        super().__init__()
        self.qimg = None
        self.plano = None
        self.setMinimumSize(460, 460)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.PointingHandCursor)

    def definir(self, img, plano):
        if img is not None:
            t = img.copy()
            t.thumbnail((1600, 1600))
            self.qimg = pil_para_qimage(t)
        self.plano = plano
        self.update()

    def mousePressEvent(self, e):
        if self.qimg is None:
            self.abrir.emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        area = QRectF(self.rect()).adjusted(18, 18, -18, -18)
        if self.qimg is None:
            self._pintar_vazia(p, area)
            return
        # cartão de fundo
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("white"))
        p.drawRoundedRect(area, 22, 22)
        area = area.adjusted(26, 26, -26, -26)
        iw, ih = self.qimg.width(), self.qimg.height()
        s = min(area.width() / iw, area.height() / ih)
        alvo = QRectF(area.center().x() - iw * s / 2, area.center().y() - ih * s / 2, iw * s, ih * s)
        p.drawImage(alvo, self.qimg)
        pl = self.plano
        if not pl:
            return
        cw, ch = alvo.width() / pl.cols, alvo.height() / pl.rows
        f = QFont()
        f.setPointSize(max(7, min(12, int(min(cw, ch) / 5))))
        f.setWeight(QFont.Black)
        p.setFont(f)
        for r in range(pl.rows):
            for k in range(pl.cols):
                q = QRectF(alvo.left() + k * cw, alvo.top() + r * ch, cw, ch)
                if (r, k) in pl.manter:
                    cor = QColor(CORES_FOLHAS[(r + k) % len(CORES_FOLHAS)])
                    fundo = QColor(cor)
                    fundo.setAlpha(28)
                    p.setBrush(fundo)
                    p.setPen(QPen(cor, 2.5))
                    p.drawRect(q)
                    if min(cw, ch) > 26:
                        etiqueta = QRectF(q.left() + 4, q.top() + 4, min(cw - 8, 58), min(ch - 8, 20))
                        p.setBrush(cor)
                        p.setPen(Qt.NoPen)
                        p.drawRoundedRect(etiqueta, 6, 6)
                        p.setPen(QColor("white"))
                        p.drawText(etiqueta, Qt.AlignCenter, "L%dC%d" % (r + 1, k + 1))
                else:
                    p.setBrush(QBrush(QColor(170, 150, 190, 110), Qt.BDiagPattern))
                    p.setPen(QPen(QColor("#B9A6CC"), 1.5, Qt.DashLine))
                    p.drawRect(q)

    def _pintar_vazia(self, p, area):
        p.setPen(QPen(QColor(ROSA), 4, Qt.DashLine))
        p.setBrush(QColor("#FFF0F7"))
        p.drawRoundedRect(area, 26, 26)
        cx, cy = area.center().x(), area.center().y()
        p.setPen(Qt.NoPen)
        for i, cor in enumerate([CIANO, LIMA, AMARELO, LARANJA]):
            p.setBrush(QColor(cor))
            p.drawRoundedRect(QRectF(cx - 62 + (i % 2) * 64, cy - 120 + (i // 2) * 78, 58, 72), 10, 10)
        f = QFont()
        f.setPointSize(20)
        f.setWeight(QFont.Black)
        p.setFont(f)
        p.setPen(QColor(ROXO))
        p.drawText(QRectF(area.left(), cy + 50, area.width(), 34), Qt.AlignCenter, "Arraste uma imagem aqui")
        f.setPointSize(14)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor("#8A5BB8"))
        p.drawText(
            QRectF(area.left(), cy + 88, area.width(), 28),
            Qt.AlignCenter,
            "ou clique para escolher  •  PNG, JPG, WEBP ou PDF",
        )


class Chip(QFrame):
    def __init__(self, titulo, cor):
        super().__init__()
        self.setStyleSheet(
            f"QFrame {{ background: {cor}; border-radius: 16px; }} QLabel {{ color: white; background: transparent; }}"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(0)
        t = QLabel(titulo.upper())
        t.setStyleSheet(
            "font-size: 11px; font-weight: 800; letter-spacing: 1px; color: rgba(255,255,255,0.85);"
        )
        self.valor = QLabel("—")
        self.valor.setStyleSheet("font-size: 20px; font-weight: 900;")
        lay.addWidget(t)
        lay.addWidget(self.valor)

    def set(self, txt):
        self.valor.setText(txt)


class Gerador(QThread):
    progresso = Signal(int, int)
    pronto = Signal(str)
    erro = Signal(str)

    def __init__(self, figura, plano, titulo, saida, dpi):
        super().__init__()
        self.figura, self.plano, self.titulo, self.saida, self.dpi = figura, plano, titulo, saida, dpi

    def run(self):
        try:
            gerar_pdf(
                self.figura,
                self.plano,
                self.titulo,
                self.saida,
                dpi=self.dpi,
                progresso=self.progresso.emit,
                cancelado=self.isInterruptionRequested,
            )
            self.pronto.emit(self.saida)
        except Cancelado:
            pass
        except Exception as ex:
            self.erro.emit(str(ex))


class Janela(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Painel A4")
        self.resize(1180, 860)
        self.setAcceptDrops(True)
        self.fonte = None
        self.mascara = None
        self.figura = None
        self.plano = None
        self.caminho = None
        self.gerador = None
        self.timer = QTimer(self, singleShot=True, interval=250, timeout=self.recalcular)

        fundo = QWidget(objectName="fundo")
        self.setCentralWidget(fundo)
        raiz = QVBoxLayout(fundo)
        raiz.setContentsMargins(0, 0, 0, 0)
        raiz.setSpacing(0)
        raiz.addWidget(Cabecalho())

        corpo = QHBoxLayout()
        corpo.setContentsMargins(22, 22, 22, 22)
        corpo.setSpacing(22)
        raiz.addLayout(corpo, 1)
        corpo.addWidget(self._montar_controles())

        # lado direito: chips + prévia
        dir_ = QVBoxLayout()
        dir_.setSpacing(14)
        chips = QGridLayout()
        chips.setSpacing(12)
        self.ch_tam = Chip("Tamanho final", ROXO)
        self.ch_folhas = Chip("Folhas a imprimir", ROSA)
        self.ch_pul = Chip("Em branco puladas", CIANO)
        self.ch_ori = Chip("Folha", LARANJA)
        for i, chip in enumerate((self.ch_tam, self.ch_folhas, self.ch_pul, self.ch_ori)):
            chips.addWidget(chip, 0, i)
        dir_.addLayout(chips)
        self.previa = Previa()
        self.previa.abrir.connect(self.escolher)
        dir_.addWidget(self.previa, 1)
        corpo.addLayout(dir_, 1)
        self.mostrar_papel()

    def _montar_controles(self):
        cartao = QFrame(objectName="cartao")
        cartao.setFixedWidth(360)
        col = QVBoxLayout(cartao)
        col.setContentsMargins(22, 20, 22, 20)
        col.setSpacing(9)

        self.bt_abrir = QPushButton("📂  Abrir imagem", objectName="abrir")
        self.bt_abrir.clicked.connect(self.escolher)
        self.lb_arquivo = QLabel("Nenhuma imagem aberta")
        self.lb_arquivo.setWordWrap(True)
        self.lb_arquivo.setStyleSheet("color:#8A5BB8; font-size:12px;")
        col.addWidget(self.bt_abrir)
        col.addWidget(self.lb_arquivo)

        col.addWidget(self._secao("TÍTULO"))
        self.ed_titulo = QLineEdit("Painel")
        col.addWidget(self.ed_titulo)

        col.addWidget(self._secao("TAMANHO DO PAINEL MONTADO"))
        eixos = QHBoxLayout()
        self.grupo = QButtonGroup(self)
        self.bt_alt = QPushButton("↕  Altura", objectName="eixo", checkable=True, checked=True)
        self.bt_lar = QPushButton("↔  Largura", objectName="eixo", checkable=True)
        for b in (self.bt_alt, self.bt_lar):
            self.grupo.addButton(b)
            eixos.addWidget(b)
            b.toggled.connect(self.agendar)
        col.addLayout(eixos)
        self.sp_medida = QDoubleSpinBox(
            decimals=1, minimum=10, maximum=2000, value=100, suffix=" cm", singleStep=5
        )
        self.sp_medida.setLocale(QLocale(QLocale.Portuguese, QLocale.Brazil))
        self.sp_medida.valueChanged.connect(self.agendar)
        col.addWidget(self.sp_medida)
        atalhos = QHBoxLayout()
        for v, cor in ((50, CIANO), (100, LIMA), (150, LARANJA), (200, ROSA)):
            b = QPushButton(f"{v / 100:g} m".replace(".", ","))
            b.setStyleSheet(
                f"QPushButton {{ background:{cor}; color:white; border:none; border-radius:10px; "
                f"padding:7px; font-weight:800; }}"
            )
            b.clicked.connect(lambda _=False, v=v: self.sp_medida.setValue(v))
            atalhos.addWidget(b)
        col.addLayout(atalhos)

        col.addWidget(self._secao("PAPEL"))
        grade = QGridLayout()
        grade.setSpacing(6)
        self.grupo_papel = QButtonGroup(self)
        self.bt_papel = {}
        for i, nome in enumerate(PAPEIS):
            w_, h_ = PAPEIS[nome]
            b = QPushButton(nome, objectName="papel", checkable=True, checked=(nome == "A4"))
            b.setToolTip(f"{w_} × {h_} mm")
            b.setCursor(Qt.PointingHandCursor)
            self.grupo_papel.addButton(b)
            self.bt_papel[nome] = b
            b.toggled.connect(self.agendar)
            grade.addWidget(b, i // 4, i % 4)
        col.addLayout(grade)
        self.lb_papel = QLabel()
        self.lb_papel.setStyleSheet("color:#8A5BB8; font-size:12px;")
        col.addWidget(self.lb_papel)
        self.bt_orient = self._grupo_opcoes(
            col, "orient", (("auto", "✨ Automática"), ("retrato", "Em pé"), ("paisagem", "Deitada")), "auto"
        )
        for b in self.bt_orient.values():
            b.toggled.connect(self.agendar)

        col.addWidget(self._secao("QUALIDADE DA IMPRESSÃO"))
        self.bt_qualidade = self._grupo_opcoes(
            col, "qualidade", [(dpi, f"{nome} · {dpi}") for dpi, nome in QUALIDADES], DPI_PADRAO
        )
        for dpi, b in self.bt_qualidade.items():
            b.setToolTip(f"{dpi} pontos por polegada. Mais alto = mais nítido e PDF maior.")

        col.addWidget(self._secao("OPÇÕES"))
        self.ck_recortar = QCheckBox("Cortar margens brancas da imagem", checked=True)
        self.ck_pular = QCheckBox("Pular folhas em branco", checked=True)
        self.ck_recortar.toggled.connect(self.aplicar_recorte)
        self.ck_pular.toggled.connect(self.agendar)
        col.addWidget(self.ck_recortar)
        col.addWidget(self.ck_pular)

        col.addStretch(1)
        self.barra = QProgressBar()
        self.barra.hide()
        col.addWidget(self.barra)
        self.bt_gerar = QPushButton("✨  Gerar PDF", objectName="gerar", enabled=False)
        self.bt_gerar.clicked.connect(self.gerar)
        col.addWidget(self.bt_gerar)
        return cartao

    def _grupo_opcoes(self, col, nome_obj, opcoes, marcado):
        """Linha de botões exclusivos; devolve {chave: botão}."""
        linha = QHBoxLayout()
        linha.setSpacing(6)
        grupo = QButtonGroup(self)
        botoes = {}
        for chave, txt in opcoes:
            b = QPushButton(txt, objectName=nome_obj, checkable=True, checked=(chave == marcado))
            b.setCursor(Qt.PointingHandCursor)
            grupo.addButton(b)
            botoes[chave] = b
            linha.addWidget(b)
        col.addLayout(linha)
        return botoes

    @staticmethod
    def _marcado(botoes):
        return next(k for k, b in botoes.items() if b.isChecked())

    def papel_atual(self):
        return self._marcado(self.bt_papel)

    def mostrar_papel(self):
        w_, h_ = PAPEIS[self.papel_atual()]
        self.lb_papel.setText(f"{self.papel_atual()}: {w_ / 10:g} × {h_ / 10:g} cm".replace(".", ","))

    def _secao(self, txt):
        rotulo = QLabel(txt, objectName="secao")
        rotulo.setContentsMargins(0, 8, 0, 0)
        return rotulo

    def gerando(self):
        return self.gerador is not None and self.gerador.isRunning()

    # arrastar e soltar
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = e.mimeData().urls()
        if urls and urls[0].isLocalFile():
            self.abrir_arquivo(urls[0].toLocalFile())

    def escolher(self):
        cam, _ = QFileDialog.getOpenFileName(
            self,
            "Escolher imagem",
            "",
            "Imagens e PDF (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.gif *.pdf)",
        )
        if cam:
            self.abrir_arquivo(cam)

    def abrir_arquivo(self, cam):
        try:
            fonte = carregar(cam)
        except Exception as ex:
            QMessageBox.warning(self, "Painel A4", f"Não consegui abrir esse arquivo.\n\n{ex}")
            return
        self.caminho = cam
        self.fonte = fonte
        self.mascara = mascara_desenho(fonte.imagem)  # calculada uma vez só, por arquivo
        img = fonte.imagem
        nome = os.path.basename(cam)
        pagina = f"  •  usando a página 1 de {fonte.paginas}" if fonte.paginas > 1 else ""
        self.lb_arquivo.setText(f"{nome}  •  {img.width} × {img.height} px{pagina}")
        self.ed_titulo.setText(os.path.splitext(nome)[0])
        self.aplicar_recorte()

    def aplicar_recorte(self):
        if self.fonte is None:
            return
        self.figura = preparar_figura(self.fonte, self.mascara, self.ck_recortar.isChecked())
        self.previa.definir(self.figura.imagem, None)
        self.recalcular()

    def agendar(self, *_):
        self.mostrar_papel()
        self.timer.start()

    def recalcular(self):
        if self.figura is None:
            return
        eixo = "altura" if self.bt_alt.isChecked() else "largura"
        self.plano = p = planejar(
            self.figura,
            self.sp_medida.value(),
            eixo,
            self.ck_pular.isChecked(),
            self.papel_atual(),
            self._marcado(self.bt_orient),
        )
        self.ch_tam.set(f"{p.larg / 10:.0f} × {p.alt / 10:.0f} cm")
        self.ch_folhas.set(f"{len(p.ordem)} de {p.total}")
        self.ch_pul.set(f"{p.vazias}")
        self.ch_ori.set(f"{p.papel} {'em pé' if p.ori == 'retrato' else 'deitada'}")
        self.previa.definir(None, p)
        self.bt_gerar.setEnabled(not self.gerando())

    def gerar(self):
        if self.plano is None or self.gerando():
            return
        titulo = self.ed_titulo.text().strip() or "Painel"
        sugestao = os.path.join(
            os.path.dirname(self.caminho or ""),
            f"{nome_arquivo_seguro(titulo)} - painel {self.papel_atual()}.pdf",
        )
        saida, _ = QFileDialog.getSaveFileName(self, "Salvar PDF", sugestao, "PDF (*.pdf)")
        if not saida:
            return
        if not saida.lower().endswith(".pdf"):
            saida += ".pdf"
        self.bt_gerar.setEnabled(False)
        self.barra.setValue(0)
        self.barra.show()
        self.gerador = Gerador(self.figura, self.plano, titulo, saida, self._marcado(self.bt_qualidade))
        self.gerador.progresso.connect(self.avancar)
        self.gerador.pronto.connect(self.terminou)
        self.gerador.erro.connect(self.falhou)
        self.gerador.start()

    def avancar(self, n, total):
        self.barra.setMaximum(total)
        self.barra.setValue(n)
        self.barra.setFormat(f"Folha {n} de {total}")

    def terminou(self, saida):
        self.barra.hide()
        self.bt_gerar.setEnabled(True)
        caixa = QMessageBox(self)
        caixa.setWindowTitle("Painel A4")
        caixa.setIcon(QMessageBox.Information)
        caixa.setText("PDF pronto! 🎉")
        caixa.setInformativeText(
            'Imprima em 100% / "Tamanho real" (desligue "Ajustar à página") '
            "e confira a régua de 5 cm numa folha antes de imprimir tudo."
        )
        abrir = caixa.addButton("Abrir PDF", QMessageBox.AcceptRole)
        caixa.addButton("OK", QMessageBox.RejectRole)
        caixa.exec()
        if caixa.clickedButton() is abrir:
            QDesktopServices.openUrl(QUrl.fromLocalFile(saida))

    def falhou(self, msg):
        self.barra.hide()
        self.bt_gerar.setEnabled(True)
        QMessageBox.critical(self, "Painel A4", f"Deu erro ao gerar o PDF:\n\n{msg}")

    def closeEvent(self, e):
        # fechar com o PDF sendo gerado derrubaria o app: pergunta, interrompe e espera a thread
        if self.gerando():
            resp = QMessageBox.question(
                self, "Painel A4", "O PDF ainda está sendo gerado. Cancelar e fechar?"
            )
            if resp != QMessageBox.Yes:
                e.ignore()
                return
            self.gerador.requestInterruption()
            self.gerador.wait()
        e.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName("Painel A4")
    app.setStyleSheet(QSS)
    janela = Janela()
    janela.show()
    if len(sys.argv) > 1:
        janela.abrir_arquivo(sys.argv[1])
    sys.exit(app.exec())
