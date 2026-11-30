"""Reproduz o planejamento por metadados e monta o pacote para revisão."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from cloud_telescope.deteccao.revisao import _escrever, _registrar
from cloud_telescope.piloto_regional_contextual.planejamento import MANIFESTO, executar
from cloud_telescope.piloto_regional_contextual.sorteio import NOME, RAIZ, SAIDA, gravar_json, ler_json, sha256

PACOTE = 'piloto_regional_contextual_planejamento.zip'
PROVA = 'verificacao_reproducao.json'


def verificar(raiz):
    pasta = raiz / SAIDA
    manifesto = ler_json(pasta / MANIFESTO)
    totais = manifesto['saidas_sha256']
    for nome, esperado in totais.items():
        if sha256(pasta / nome) != esperado:
            raise ValueError(f'Arquivo de planejamento divergente: {nome}')
    with TemporaryDirectory(prefix='piloto_contextual_replica_') as tmp:
        replica = Path(tmp)
        executar(raiz, replica)
        if sha256(replica / MANIFESTO) != sha256(pasta / MANIFESTO):
            raise ValueError('O planejamento divergiu na reprodução.')
    gravar_json(pasta / PROVA, {
        'status': 'verificada', 'arquivos_reproduzidos': len(totais) + 1,
        'manifesto_sha256': sha256(pasta / MANIFESTO),
        'escopo': 'documentos, chaves de disponibilidade e esquema SQLite',
    })
    return pasta / PROVA


def empacotar(raiz):
    pasta = raiz / SAIDA
    destino = pasta.parent / PACOTE
    manifesto = ler_json(pasta / MANIFESTO)
    prova = ler_json(pasta / PROVA)
    if (prova['status'] != 'verificada' or prova['manifesto_sha256'] != sha256(pasta / MANIFESTO)
            or any(sha256(pasta / p) != h for p, h in manifesto['saidas_sha256'].items())):
        raise ValueError('A verificação não corresponde ao planejamento publicado.')
    if destino.exists():
        raise FileExistsError(destino)
    originais = {**manifesto['arquivos_protocolo_e_fichas_sha256'], **ler_json(pasta / NOME)['assinaturas']}
    if any(sha256(raiz / p) != h for p, h in originais.items()):
        raise ValueError('Um insumo do pacote diverge do manifesto.')
    anexos = [pasta / n for n in (*manifesto['saidas_sha256'], MANIFESTO, PROVA,
                                  'reproducao.md', 'relatorio_testes.txt')]
    anexos.extend(raiz / p for p in originais)
    anexos.extend((raiz / 'tests/marco_04').glob('test_piloto_regional_contextual_*.py'))
    anexos.append(Path(__file__).resolve())
    with TemporaryDirectory(prefix='zip_contextual_', dir=pasta.parent) as tmp:
        arquivo = Path(tmp) / PACOTE
        indice = []
        with ZipFile(arquivo, 'x') as z:
            for p in sorted(set(anexos)):
                nome, dados, registro = _registrar(raiz, p)
                if registro['arquivo_original'] != nome:
                    raise ValueError(f'O pacote deve publicar o artefato completo: {nome}')
                _escrever(z, nome, dados)
                indice.append(registro)
            _escrever(z, 'indice_pacote.json', json.dumps(indice, ensure_ascii=False, indent=2).encode('utf-8'))
        with ZipFile(arquivo) as z:
            falha = z.testzip()
            if falha:
                raise ValueError(f'Arquivo corrompido no ZIP: {falha}')
        arquivo.rename(destino)
    return destino


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('acao', choices=['verificar', 'empacotar'])
    args = p.parse_args()
    print({'verificar': verificar, 'empacotar': empacotar}[args.acao](RAIZ))
