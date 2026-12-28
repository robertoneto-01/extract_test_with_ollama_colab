# doc-annotator

Pré-anotação de documentos brasileiros com um modelo de visão (Ollama) rodando em uma GPU do Google Colab, controlada pelo terminal com o Colab CLI.

O modelo lê cada foto e sugere o valor de cada campo. Uma pessoa revisa as sugestões em uma planilha, e o resultado revisado vira o conjunto de referência para medir a extração de texto. **A saída do modelo é uma sugestão, não a resposta certa.**

## Arquivos

| Arquivo | Função |
|---|---|
| `annotation.yaml` | Modelo, caminhos no Drive, prompt e campos de cada classe |
| `run_colab.sh` | Comandos `start`, `annotate` e `stop` |
| `setup_ollama.py` | Instala o Ollama no Colab, sobe o servidor e baixa o modelo |
| `annotate.py` | Anota as imagens e gera a planilha de revisão |
| `test_annotate.py` | Testes locais com um servidor Ollama falso |

## Requisitos

- Linux ou macOS (o Colab CLI não tem suporte a Windows)
- Conta Google com acesso ao Colab e ao Drive onde estão as imagens
- [uv](https://docs.astral.sh/uv/)

```bash
uv tool install google-colab-cli
```

## Preparação

### 1. Imagens

Crie no Drive uma pasta por classe. O nome da pasta precisa ser igual ao da classe em `document_fields`, no `annotation.yaml`.

```
MyDrive/ocr_benchmark/images/
├── CNH-FRONT/
│   ├── foto_001.jpg
│   └── foto_002.jpg
├── RG-BACK/
├── CIN-FRONT/
└── CIN-BACK/
```

- Formatos aceitos: `.jpg`, `.jpeg` e `.png`.
- Pastas sem campos no YAML são ignoradas, com aviso no terminal.
- Subpastas dentro de uma classe não são lidas.
- O nome do arquivo aparece no terminal e na planilha. Não use CPF nem nome de cliente.
- Misture fotos boas e ruins (reflexo, borradas, tortas). Só com fotos boas, a métrica sai otimista.

### 2. Campos

Revise `document_fields` no `annotation.yaml`. Os campos que vêm preenchidos são um ponto de partida. Cada linha é `nome_do_campo: descrição`, e a descrição vai para o prompt.

```yaml
document_fields:
  CNH-FRONT:
    nome: nome completo do titular
    cpf: número do CPF
```

## Uso

```bash
chmod +x run_colab.sh
./run_colab.sh start
./run_colab.sh annotate
./run_colab.sh stop
```

- `start` cria a sessão com GPU T4, monta o Drive, instala o Ollama e baixa o modelo. Rode uma vez por sessão. Pode pedir autorização da conta Google.
- `annotate` envia o `annotation.yaml` atual e anota as imagens. Pode ser repetido quantas vezes for preciso.
- `stop` encerra a máquina. **Rode sempre ao terminar**, porque a sessão ligada consome a cota do Colab.

A sessão se chama `ocr`. Para usar outro nome, repita a variável nos três comandos:

```bash
SESSION=teste ./run_colab.sh start
```

Por padrão são anotadas 10 imagens, distribuídas entre as classes. Para anotar todas, use `max_images: 0`.

## Resultado

Os arquivos ficam no Drive, em uma pasta por combinação de modelo e versão do prompt:

```
MyDrive/ocr_benchmark/annotations/qwen3-vl_8b-instruct-q4_K_M__v1/
├── json/CNH-FRONT/foto_001.jpg.json
└── revisao.xlsx
```

Cada JSON guarda os campos, o modelo, a versão do prompt e o tempo de resposta. Campo que o modelo não leu fica como `null`.

## Revisão

Abra o `revisao.xlsx` e confira **todas** as linhas olhando a imagem original.

| `status` | Quando usar | `valor_correto` |
|---|---|---|
| `ok` | A sugestão está idêntica ao documento | Vazio |
| `corrigir` | O campo é legível, mas a sugestão está errada ou vazia | Valor correto |
| `ilegivel` | O campo existe, mas não dá para ler | Vazio |
| `ausente` | O campo não existe nesse documento | Vazio |

Uma sugestão preenchida em um campo `ilegivel` ou `ausente` é um **valor inventado** pelo modelo.

- Feche a planilha antes de rodar `annotate` de novo. A revisão já feita é preservada e só entram linhas novas.
- Edite em formato `.xlsx`. Converter para CSV pode apagar zeros à esquerda dos números.
- Transcreva umas 20 fotos sem olhar a sugestão e compare com a revisão. Isso mostra se você está aceitando erros por parecerem certos.

## Quando trocar a versão do prompt

Imagens já anotadas são puladas. Se mudar o prompt, os campos ou o tratamento da imagem, troque também `prompt.version` (por exemplo, `v2`). Isso cria outra pasta e refaz as anotações. Trocar só o modelo já cria uma pasta nova.

## Configuração

| Chave | Padrão | Efeito |
|---|---|---|
| `ollama.model` | `qwen3-vl:8b-instruct-q4_K_M` | Modelo usado. Se trocar, rode `stop` e `start` para baixá-lo |
| `ollama.context_length` | `8192` | Contexto. Reduza se faltar memória na GPU |
| `ollama.max_output_tokens` | `1024` | Limite da resposta |
| `ollama.timeout_seconds` | `300` | Tempo máximo por imagem |
| `image.max_side` | `1600` | Maior lado da imagem enviada, em pixels |
| `run.max_images` | `10` | Total de imagens consideradas. `0` usa todas |

## Problemas comuns

| Sintoma | O que fazer |
|---|---|
| `Pasta de imagens não encontrada` | Confira `paths.images_dir` e se o Drive foi montado |
| `O Ollama não subiu` | Baixe o log: `colab download -s ocr /content/ollama.log ollama.log` |
| `resposta cortada` | Aumente `max_output_tokens` |
| `HTTPError` 404 em todas as imagens | O modelo do YAML não foi baixado. Rode `stop` e `start` |
| Falha em algumas imagens | Rode `annotate` de novo. Só as que falharam são refeitas |
| `start` parou no meio | Rode `stop` e depois `start` |
| GPU indisponível | Tente mais tarde ou troque `T4` no `run_colab.sh` por outra GPU do seu plano |
| Sessão caiu | Rode `start` e `annotate`. O que já foi salvo no Drive é mantido |

## Testes

Rodam na sua máquina, sem GPU e sem Colab:

```bash
pip install pytest pyyaml requests pillow openpyxl
pytest
```

Eles cobrem a retomada, a preservação da revisão, os zeros à esquerda e as respostas cortadas. A execução no Colab com o modelo real não é coberta.

## Cuidados com os dados

- As imagens contêm dados pessoais. Não coloque imagens, JSONs ou planilhas no Git.
- O terminal mostra só nome do arquivo, tempo e quantidade de campos, nunca os valores extraídos.
- As imagens revisadas são o conjunto de teste. Não use essas fotos, nem outras do mesmo documento, em treino.
