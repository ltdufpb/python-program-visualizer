# Simulador passo a passo

Executa um programa Python, grava cada passo e mostra a gravação no navegador: a
linha executada, as variáveis, os objetos, a saída e uma explicação em português.

Esta pasta não depende do resto do projeto. Por isso, pode ser copiada para outro
projeto ou virar um repositório próprio.

| Pasta | Conteúdo |
|---|---|
| `recorder/` | `trace-program.py` grava; `sandbox/` executa em container; `program_pictures/` captura janelas e imagens |
| `web/` | `visualizer.js` e `visualizer.css` desenham; `demo.html` é uma demonstração, aberta direto no navegador |
| `tests/` | `python3 -m unittest discover tests`, nesta pasta |

## O que o leitor vê

**`range`.** O objeto mostra os números que o `range` produz, com o atual do laço em
destaque, e também início, fim e passo. Acima de 12 números, aparecem só os
primeiros, os vizinhos do atual e os últimos.

**Dicionários.** A seta de uma chave é contínua, e a de um valor é pontilhada.

**Destaque.** Um toque em uma variável destaca a variável, a seta e os valores dela
e esmaece o resto; outro toque no mesmo lugar volta ao normal. Um toque em um objeto
destaca tudo o que está ligado a ele: as variáveis e coleções que levam até ele e os
objetos que ele contém. Um toque no título de um contexto destaca todas as variáveis
dele. Também funciona nas linhas de listas, tuplas, conjuntos e dicionários. Em um
dicionário destacado, cada par tem uma cor. O destaque continua quando se muda de
passo.

**Imagens.** O simulador mostra, no passo em que aparece, toda imagem que o
programa produz:

| O programa usa | O que é mostrado |
|---|---|
| `matplotlib` e bibliotecas baseadas nele | os gráficos, a cada `show()` |
| Pillow | a imagem, a cada `show()` |
| `turtle` | o desenho, crescendo passo a passo |
| `tkinter` | a janela, quando chega ao `mainloop()` |
| qualquer biblioteca | arquivos PNG, JPG, GIF, SVG e WebP que o programa salva |

## Gravar

    python3 recorder/trace-program.py programa.py --inputs '["135"]' > gravacao.json

| Opção | Efeito |
|---|---|
| `--inputs` | lista JSON com as linhas que o usuário digita |
| `--max-steps` | limite de passos; o padrão é 300 |
| `--detail expressions` | grava também os resultados intermediários |
| `--random-seed` | fixa os números sorteados pelo módulo `random` |

Requer apenas Python; as versões 3.11 e 3.13 são testadas. A ordem em que
conjuntos de textos aparecem é fixada pela variável de ambiente `PYTHONHASHSEED`.

O comando acima executa o programa **sem isolamento**. Para isolar, use
`sandbox.run_recorder(caminho, *opções)`, que cria um container do Podman, sem root e
sem rede. O programa vê só a própria pasta, em modo de leitura, e uma pasta
temporária que some no fim. Bibliotecas usadas pelos programas entram em
`recorder/sandbox/Containerfile`; a imagem é criada na primeira vez. Com
`VISUALIZER_SANDBOX=none`, o programa é executado diretamente: use só com programas em
que você confia.

## Mostrar

```html
<link rel="stylesheet" href="visualizer.css">
<script src="visualizer.js"></script>
<script>ProgramVisualizer.show(elemento, gravacao);</script>
```

`show` desenha no fim de `elemento` e retorna o simulador. A opção
`{ lines: [...] }` recebe elementos com as linhas do programa já coloridas. A fonte dos
textos vem da página; a dos avisos dentro dos objetos, da variável CSS `--viz-text`.

## Formato da gravação

O campo `format` identifica a versão, hoje 1. O simulador recusa outra versão. Quando
uma mudança impedir a leitura das gravações antigas, aumente o número em
`trace-program.py` e em `visualizer.js`.

| Campo | Conteúdo |
|---|---|
| `program`, `source` | nome do arquivo e texto do programa |
| `output`, `typed` | saída completa e os trechos dela digitados pelo usuário |
| `steps` | passos, descritos abaixo |
| `objects` | estados dos objetos; cada estado diferente aparece uma vez |
| `limit` | linha em que o limite de passos foi atingido, se foi |
| `failure` | tipo da exceção que interrompeu o programa, se houve |
| `pictures` | imagens: `name`, `type` e `data`, em base64 |

Cada passo tem:

| Campo | Conteúdo |
|---|---|
| `line`, `next` | primeira e última linhas da parte já executada e da próxima |
| `say`, `will` | o que aconteceu e o que vai acontecer |
| `kind` | tipo do passo, como `start` e `return` |
| `out` | quantos caracteres da saída já existem |
| `frames` | contextos, com `label`, `names` (variável e número do objeto) e `caller` |
| `heap` | número de cada objeto e a posição do seu estado em `objects` |
| `marks` | item em que cada laço está |
| `result`, `error`, `focus`, `pictures` | só em alguns passos: valor retornado, exceção, trecho em destaque e imagens visíveis |

Um objeto tem `type` e, conforme o tipo, `text`, `items`, `pairs`, `members`, `range`,
`attributes`, `links` e `more` (quantos itens ficaram de fora).

O simulador lê o endereço de cada imagem em `src`, que o gravador não preenche. Salve
as imagens em arquivos ou use `data:image/<type>;base64,<data>`.

## Uso em outro projeto

Copie `recorder/trace-program.py`, `recorder/program_pictures/`, `web/visualizer.js`,
`web/visualizer.css` e `LICENSE`, e anote o número de `VERSION`. Não altere a cópia:
faça a mudança aqui, aumente a versão e copie de novo.

**No PyPAM**, o editor que os alunos usam, a integração ainda não foi feita. O caminho
previsto é:

1. O programa é executado como hoje, e o PyPAM guarda as linhas que o aluno digitou.
   Hoje elas chegam tecla a tecla pelo terminal e precisam ser reunidas, com as
   correções feitas com Backspace.
2. Se o aluno pedir o passo a passo, um segundo container executa o gravador com as
   mesmas entradas, sob os mesmos limites.
3. A página mostra a gravação com `ProgramVisualizer.show`.

O que considerar:

- **Limites.** Com 48 MB de memória, 20% de um núcleo e 15 processos, como no PyPAM,
  300 passos de um laço que aumenta uma lista levaram 1,5 s e produziram 190 KB. A
  medida usou a imagem `slim` do Python 3.13; o PyPAM usa a `alpine`.
- **Laço infinito.** A gravação para no limite de passos e continua útil: mostra ao
  aluno por que o laço não termina. O campo `limit` indica o caso.
- **Duas execuções podem diferir.** Números sorteados, data e ordem de conjuntos mudam.
  Compare a saída gravada com a original e avise o aluno se forem diferentes.
- **Gravação não confiável.** Ela é produzida no mesmo processo do código do aluno, que
  pode adulterar o resultado. Limite o tamanho, confira se é um JSON e envie só ao
  próprio aluno. O simulador insere os textos sem interpretar HTML.
- **Bloqueios do PyPAM.** A verificação de `check_code_safety` vale para o código do
  aluno, antes da gravação, e não para o gravador.

## Extrair para um repositório próprio

    git subtree split --prefix=visualizer -b visualizer

O ramo criado tem só esta pasta, com o histórico desde que ela existe com esta
organização. O teste `tests/test_standalone.py` garante que nada aqui depende do resto
do projeto.
