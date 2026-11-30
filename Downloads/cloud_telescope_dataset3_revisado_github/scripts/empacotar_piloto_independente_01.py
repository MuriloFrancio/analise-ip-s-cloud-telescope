"""Prepara o pacote compacto de revisão do piloto único."""

import argparse
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from cloud_telescope.deteccao.revisao import _escrever, _registrar
from cloud_telescope.deteccao.verificar import sha256
from cloud_telescope.piloto_independente.execucao import CONGELAMENTO, MANIFESTO, RAIZ, SAIDA

NOME = 'piloto_independente_01_revisao.zip'
EXTENSOES = {'.csv', '.json', '.md', '.png', '.txt'}


def empacotar(raiz):
    raiz = Path(raiz).resolve()
    pasta = raiz / SAIDA
    destino = pasta.parent / NOME
    if destino.exists():
        raise FileExistsError(destino)
    comprovante = json.loads((pasta / 'verificacao_reproducao.json').read_text(encoding='utf-8'))
    if comprovante['status'] != 'verificada' or comprovante['manifesto_sha256'] != sha256(pasta / MANIFESTO):
        raise ValueError('O manifesto não tem verificação de reprodução válida.')
    testes = pasta / 'relatorio_testes.txt'
    texto_testes = testes.read_text(encoding='utf-16' if testes.read_bytes()[:2] == b'\xff\xfe' else 'utf-8-sig')
    if not re.search(r'^\d+ passed in [\d.]+s$', texto_testes, re.MULTILINE):
        raise ValueError('O pacote requer o relatório da suíte com êxito.')
    congelado = json.loads((pasta / CONGELAMENTO).read_text(encoding='utf-8'))
    manifesto = json.loads((pasta / MANIFESTO).read_text(encoding='utf-8'))
    fontes = {**congelado['arquivos_pre_analise_sha256'], **manifesto['resultados_sha256']}
    if any(sha256(pasta / a) != h for a, h in fontes.items()):
        raise ValueError('Arquivos publicados divergem do manifesto.')
    anexos = [p for p in pasta.rglob('*') if p.is_file() and p.suffix.lower() in EXTENSOES]
    anexos.extend(raiz / rel for rel in congelado['configuracoes_e_codigo_sha256'])
    anexos.extend(sorted((raiz / 'tests/marco_04').glob('test_*piloto_independente*.py')))
    anexos.extend(raiz / n for n in (
        'outputs/marco_03/fase_33/relatorio_fase_33.md',
        'outputs/marco_04/fase_42/relatorio_fase_42.md',
        'docs/marco_04/protocolo_selecao_piloto_independente_01.md',
        'scripts/empacotar_piloto_independente_01.py',
    ))
    with TemporaryDirectory(prefix='piloto_01_zip_', dir=destino.parent) as tmp:
        arquivo = Path(tmp) / NOME
        with ZipFile(arquivo, 'x') as zipado:
            registros = []
            for p in sorted(set(anexos)):
                nome, dados, registro = _registrar(raiz, p)
                _escrever(zipado, nome, dados)
                registros.append(registro)
            _escrever(zipado, 'indice_pacote.json', json.dumps(
                {'experimento': SAIDA.name, 'arquivos': registros}, indent=2, ensure_ascii=False,
            ).encode('utf-8'))
        with ZipFile(arquivo) as zipado:
            erro = zipado.testzip()
            if erro:
                raise ValueError(f'Artefato ZIP corrompido: {erro}')
        arquivo.rename(destino)
    return destino


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--raiz', type=Path, default=RAIZ)
    args = parser.parse_args()
    print(empacotar(args.raiz))
