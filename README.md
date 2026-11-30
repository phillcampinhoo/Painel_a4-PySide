<p align="center">
  <img src="icone.png" width="128" alt="Ícone do Painel A4">
</p>

<h1 align="center">Painel A4</h1>

<p align="center">
  Amplie qualquer imagem para o tamanho real que você quiser e imprima em folhas comuns para emendar.
</p>

<p align="center">
  <img src="docs/tela-previa.png" width="820" alt="Tela do Painel A4 com a prévia das folhas">
</p>

## O que ele faz

Você abre uma imagem, diz quanto o painel montado deve medir (por exemplo, 1,5 m de altura) e escolhe o papel. O app divide a figura em folhas, mostra a prévia e gera um PDF pronto para imprimir, recortar e colar.

- **Tamanho real exato:** a medida vale para a figura, de ponta a ponta. A outra dimensão é calculada na proporção certa.
- **Vários papéis:** A4, A3, A5, Carta, Ofício, Legal e Tabloide. A orientação pode ser automática (a que gasta menos folhas), em pé ou deitada.
- **Pula folhas em branco:** folhas que não teriam nenhuma parte do desenho não são impressas. Se duas partes ficarem soltas, ele mantém as folhas que ligam uma à outra, para dar para alinhar.
- **Pronto para montar:** a 1ª página traz um mapa com o nome de cada folha (L1C1, L1C2…). Cada folha vem com a linha de recorte, a aba cinza de colagem e uma régua de 5 cm para conferir a escala.
- **Corta as margens brancas** em volta do desenho, para a medida valer só para a figura.
- **Aceita** PNG, JPG, WEBP, BMP, TIFF, GIF e PDF (usa a 1ª página). PDFs vetoriais são renderizados direto na resolução final, então continuam nítidos mesmo em painéis grandes.
- **Qualidade ajustável:** 150, 200 ou 300 dpi. Fotos vão para o PDF em JPEG e desenhos sem perda, para o arquivo não ficar enorme.
- **Arrastar e soltar:** é só arrastar a imagem para a janela.

<p align="center">
  <img src="docs/pdf-gerado.png" width="820" alt="Mapa de montagem e uma folha do PDF gerado">
</p>

## Como rodar

Precisa do Python 3.9 ou mais novo.

```bash
git clone https://github.com/phillcampinhoo/Painel_a4-PySide.git
cd Painel_a4-PySide
pip3 install -r requirements.txt
python3 painel_a4_app.py
```

Também dá para abrir uma imagem direto:

```bash
python3 painel_a4_app.py minha-imagem.png
```

## Organização do código

- `nucleo.py`: abre a imagem, planeja a divisão em folhas e gera o PDF. Não depende do Qt.
- `painel_a4_app.py`: a interface em PySide6.
- `tests/`: testes do núcleo.

Para rodar os testes e o verificador de estilo:

```bash
pip3 install -r requirements-dev.txt
python3 -m pytest
ruff check . && ruff format --check .
```

## Como imprimir e montar

1. Imprima em **100% / "Tamanho real"**, com a opção "Ajustar à página" desligada.
2. Antes de imprimir tudo, imprima uma folha e meça a régua de 5 cm.
3. Siga o mapa da 1ª página. Recorte só nas linhas vermelhas tracejadas (em cima e à esquerda).
4. Encoste a borda recortada no limite da imagem da folha vizinha, por cima da aba cinza, e cole.

## Feito com

- [PySide6](https://doc.qt.io/qtforpython-6/) (Qt) para a interface
- [ReportLab](https://www.reportlab.com/opensource/) para gerar o PDF
- [Pillow](https://python-pillow.org/) para as imagens
- [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) para abrir PDFs
