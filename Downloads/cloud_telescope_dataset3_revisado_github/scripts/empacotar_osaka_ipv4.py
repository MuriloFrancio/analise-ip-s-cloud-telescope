"""Entrega as saídas verificadas do piloto em um arquivo ZIP compacto."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from cloud_telescope.deteccao.revisao import _escrever, _registrar
from cloud_telescope.osaka_ipv4.execucao import MANIFESTO, PROVA, RAIZ, SAIDA
from cloud_telescope.osaka_ipv4.entradas import PLANEJAMENTO
from cloud_telescope.piloto_regional_contextual.sorteio import ler_json, sha256

PACOTE = 'osaka_investigacao_ipv4_revisao.zip'


def empacotar(raiz):
    pasta = raiz / SAIDA
    destino = pasta.parent / PACOTE
    if destino.exists():
        raise FileExistsError(destino)
    manifesto = ler_json(pasta / MANIFESTO)
    prova = ler_json(pasta / PROVA)
    hashes = manifesto['saidas_sha256']
    if (prova['status'] != 'verificada' or sha256(pasta / MANIFESTO) != prova['manifesto_sha256']
            or any(sha256(pasta / a) != h for a, h in hashes.items())):
        raise ValueError('Os resultados precisam corresponder à reprodução verificada.')
    codigo = manifesto['codigo_e_documentos_sha256']
    if any(sha256(raiz / p) != h for p, h in codigo.items()):
        raise ValueError('Código ou documentação divergente das versões reproduzidas.')
    nomes = [MANIFESTO, PROVA, 'reproducao.md', 'relatorio_testes.txt', *hashes]
    anexos = [pasta / a for a in nomes]
    anexos.extend(raiz / a for a in codigo)
    anexos.extend((raiz / 'tests/marco_04').glob('test_osaka_ipv4_*.py'))
    anexos.extend(raiz / PLANEJAMENTO / p for p in (
        'protocolo_congelado.json', 'hipoteses_pre_registradas.json', 'datas_placebo_planejadas.csv',
        'catalogo_acontecimentos.json', 'cobertura_e_limitacoes.json', MANIFESTO, PROVA,
        'plano_matematico_piloto_regional_contextual.md',
    ))
    anexos.extend(raiz / a for a in (
        'outputs/analise_regional/conferencia_regional.json',
        'outputs/marco_04/fase_42_auditoria/inventario_esquemas_geograficos.csv',
        'scripts/extrair_metricas_regionais.py', 'scripts/extrair_comportamento_populacao.py',
        'scripts/enriquecer_b1_regioes.py', 'scripts/investigar_cve_cloud_telescope.py',
        'scripts/metricas.py', 'scripts/capturas.py', 'scripts/inspecionar_pcaps_recorte.py', 'sql/schema.sql',
    ))
    anexos.append(Path(__file__).resolve())
    with TemporaryDirectory(prefix='osaka_zip_', dir=destino.parent) as tmp:
        r = Path(tmp) / PACOTE
        itens = []
        with ZipFile(r, 'x') as z:
            for caminho in sorted(set(anexos)):
                nome, dados, info = _registrar(raiz, caminho)
                if info['arquivo_original'] != nome:
                    raise ValueError(f'O pacote espera os resultados completos: {nome}')
                _escrever(z, nome, dados)
                itens.append(info)
            _escrever(z, 'indice_pacote.json', json.dumps(itens, ensure_ascii=False, indent=2).encode('utf-8'))
        with ZipFile(r) as z:
            falha = z.testzip()
            if falha:
                raise ValueError(f'Falha de integridade no ZIP: {falha}')
        r.rename(destino)
    return destino


if __name__ == '__main__':
    print(empacotar(RAIZ))
