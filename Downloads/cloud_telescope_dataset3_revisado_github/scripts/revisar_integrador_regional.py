"""Congela a configuração validada e prepara os arquivos para revisão."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from cloud_telescope.deteccao.revisao import _escrever
from cloud_telescope.estudo_regional.integrador import MANIFESTO, PROVA, RAIZ, SAIDA
from cloud_telescope.piloto_regional_contextual.sorteio import gravar_json, ler_json, sha256

NOME = 'integrador_regional_osaka_revisao.zip'
CONGELAMENTO = 'congelamento_transferencia.json'


def empacotar(raiz):
    pasta = raiz / SAIDA
    destino = pasta.parent / NOME
    if destino.exists():
        raise FileExistsError(destino)
    m = ler_json(pasta / MANIFESTO)
    prova = ler_json(pasta / PROVA)
    arq_hash = sha256(pasta / MANIFESTO)
    if m['regiao'] != 'ap-northeast-3' or prova['status'] != 'verificada' or prova['manifesto_sha256'] != arq_hash:
        raise ValueError('Osaka precisa estar reproduzida antes do congelamento.')
    fontes = {**m['entradas_sha256'], **m['codigo_sha256']}
    if any(sha256(raiz / p) != h for p, h in fontes.items()):
        raise ValueError('Código ou fonte publicada diverge do manifesto.')
    if any(sha256(pasta / p) != h for p, h in m['saidas_sha256'].items()):
        raise ValueError('Saída do integrador diverge da versão reproduzida.')
    gate = ler_json(pasta / 'gate_documental.json')
    congelamento = {
        'regiao_de_desenvolvimento': m['regiao'], 'versao': m['versao'], 'manifesto_sha256': arq_hash,
        'regioes_executadas_nesta_publicacao': [m['regiao']],
        'status': 'congelado_apos_validacao_tecnica_em_osaka', 'validacao_fora_do_desenvolvimento': 'pendente',
        'regras_sha256': gate['regras_sha256'], 'codigo_sha256': m['codigo_sha256'],
        'contratos_saida_sha256': sha256(pasta / 'contratos_saida.json'),
        'ordem_documental_para_proximo_teste': 'outputs/marco_04/piloto_regional_contextual/sorteio_regioes.json',
        'criterio': 'Escolher região antes do tráfego e preparar catálogo local próprio. Reutilizar regras, contratos e código congelados.',
    }
    publicado = pasta / CONGELAMENTO
    if publicado.exists():
        if ler_json(publicado) != congelamento:
            raise ValueError('O protocolo de transferência já foi congelado com outras assinaturas.')
    else:
        gravar_json(publicado, congelamento)
    anexos = [pasta / p for p in (*m['saidas_sha256'], MANIFESTO, PROVA, CONGELAMENTO, 'relatorio_testes.txt', 'reproducao.md')]
    anexos.extend(raiz / p for p in [*gate['regras_sha256'], *m['codigo_sha256']])
    anexos.extend((raiz / 'tests/marco_04').glob('test_*integrador.py'))
    anexos.append(Path(__file__).resolve())
    with TemporaryDirectory(prefix='integrador_zip_', dir=destino.parent) as tmp:
        arq = Path(tmp) / NOME
        indice = {}
        with ZipFile(arq, 'x') as z:
            for p in sorted(set(anexos)):
                nome = p.relative_to(raiz).as_posix()
                if not p.resolve().is_relative_to(raiz) or p.suffix not in {'.md', '.json', '.csv', '.txt', '.py', '.png'}:
                    raise ValueError(f'Artefato incompatível com o pacote: {nome}')
                _escrever(z, nome, p.read_bytes())
                indice[nome] = {'sha256': sha256(p), 'bytes': p.stat().st_size}
            _escrever(z, 'indice_pacote.json', json.dumps(indice, indent=2, ensure_ascii=False).encode('utf-8'))
        with ZipFile(arq) as z:
            falha = z.testzip()
            if falha:
                raise ValueError(f'Artefato ZIP corrompido: {falha}')
        arq.rename(destino)
    return destino


if __name__ == '__main__':
    print(empacotar(RAIZ))
