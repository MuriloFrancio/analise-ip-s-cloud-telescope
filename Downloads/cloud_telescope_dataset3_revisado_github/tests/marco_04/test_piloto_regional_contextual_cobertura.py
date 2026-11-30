from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from cloud_telescope.piloto_regional_contextual.cobertura import (
    _projetar, planejar_placebos, provar_cobertura,
)


def _fontes():
    datas = pd.date_range('2023-10-01','2024-03-04').strftime('%Y-%m-%d')
    total = pd.DataFrame({
        'regiao':'ap-northeast-3','data_utc':datas,'escopo':'TOTAL','cobertura':'observada',
    })
    if_ = total.loc[total.data_utc.between('2023-12-01','2024-02-29')].copy().assign(estado_if='disponivel')
    historico = total.assign(escopo='TCP/8443',estado_nb='ajustado_ml')
    historico.loc[historico.data_utc.eq('2024-01-01'),'estado_nb']='historico_insuficiente'
    return {'marco_02_series':total,'marco_02_if':if_,'exp06_nb2':historico}


def test_leitura_projeta_somente_colunas_de_cobertura():
    with TemporaryDirectory(prefix='grade_contextual_') as d:
        fonte = Path(d)/'exemplo.csv'
        fonte.write_text(
            'regiao,data_utc,escopo,cobertura,estado,pacotes,score_samples,sinalizado_p05\n'
            'ap-northeast-3,2024-01-01,TOTAL,observada,disponivel,x,x,x\n',
            encoding='utf-8',
        )
        proj = _projetar(fonte,'estado')
    assert list(proj) == ['regiao','data_utc','escopo','cobertura','estado']


def test_porta_historica_sem_if_e_porta_nova_ficam_distintas():
    f = _fontes()
    regiao = 'ap-northeast-3'
    diaria,hist = provar_cobertura(f,regiao,'TCP/8443','2023-12-31T21:30-03:00',(1,))
    h = hist.iloc[0]
    assert h.ancora_utc == '2024-01-01'
    assert h.n_dias_esperados == h.n_dias_exposicao_total_destino == 3
    assert h.n_dias_disponiveis_exp06_serie == 3
    assert h.n_dias_disponiveis_exp06_nb2 == 2
    assert not h.escopo_publicado_marco_02_if
    assert diaria.marco_02_if.eq('escopo_sem_publicacao').all()
    _,nova = provar_cobertura(f,regiao,'UDP/45678','2024-01-01',(1,))
    n = nova.iloc[0]
    assert n.servico_consultavel_em_tese_por_esquema
    assert not n.escopo_publicado_exp06_serie and not n.escopo_publicado_marco_02_series
    assert n.n_dias_exposicao_total_destino == 3


def test_placebos_excluem_sobreposicao_fechada_com_outra_ancora():
    f = _fontes()
    centros,r = planejar_placebos(
        f,'ap-northeast-3','TOTAL','2024-01-01',7,ancoras_proprias=('2024-02-05',),
    )
    c = centros.set_index('data_utc')
    assert c.at['2024-01-22','sobrepoe_janela_outra_ancora_propria']
    assert not c.at['2024-01-22','centro_elegivel']
    assert c.at['2024-01-15','sobrepoe_janela_focal']
    assert not c.at['2024-01-15','centro_elegivel']
    assert c.at['2023-12-11','centro_elegivel']
    assert r['atinge_quatro_centros']
    assert not r['tem_ambos_lados']
    assert r['n_janelas_disjuntas'] == 2
    assert not r['suporte_calendario_possivel']


def test_exposicao_total_para_porta_nova_conserva_identidade_de_proxy():
    f = _fontes()
    _, sem = planejar_placebos(f,'ap-northeast-3','UDP/45678','2024-01-01',7)
    _, proxy = planejar_placebos(f,'ap-northeast-3','UDP/45678','2024-01-01',7,fonte='exposicao_total_destino')
    assert not sem['janela_focal_completa']
    assert proxy['janela_focal_completa'] and proxy['fonte_disponibilidade']=='exposicao_total_destino'



def test_inspecao_de_origem_depende_exclusivamente_do_esquema(monkeypatch):
    from contextlib import closing
    import sqlite3

    from cloud_telescope.piloto_regional_contextual import cobertura

    conectar = sqlite3.connect
    with TemporaryDirectory(prefix='origem_contextual_') as d:
        raiz = Path(d)
        banco = raiz / cobertura.BANCO
        banco.parent.mkdir(parents=True)
        with closing(conectar(banco)) as c, c:
            c.executescript('''
                CREATE TABLE diario(
                    regiao TEXT, dia TEXT, classe TEXT, pacotes INTEGER, tcp INTEGER, udp INTEGER, icmp INTEGER,
                    outros INTEGER, PRIMARY KEY(regiao,dia,classe)
                );
                CREATE TABLE sensor_dia(
                    regiao TEXT, dia TEXT, sensor TEXT, PRIMARY KEY(regiao,dia,sensor)
                );
                CREATE TABLE portas_diarias(
                    regiao TEXT, dia TEXT, classe TEXT, protocolo TEXT, porta INTEGER,
                    pacotes INTEGER, tcp_syn INTEGER, PRIMARY KEY(regiao,dia,classe,protocolo,porta)
                );
                CREATE TABLE ip_regiao_dia(
                    ip BLOB, regiao TEXT, dia TEXT, PRIMARY KEY(ip,regiao,dia)
                );
                CREATE INDEX idx_presenca ON ip_regiao_dia(regiao,dia);
            ''')

        def so_metadados(*args, **kwargs):
            c = conectar(*args, **kwargs)

            def autorizar(acao, tabela, *_):
                if acao == sqlite3.SQLITE_READ and tabela in {'ip_regiao_dia','portas_diarias','sensor_dia','diario'}:
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            c.set_authorizer(autorizar)
            return c

        monkeypatch.setattr(cobertura.sqlite3, 'connect', so_metadados)
        a = cobertura.inspecionar_servicos_sqlite(raiz)
        assert a['origem_ipv4_consultavel_em_teoria']
        assert a['dimensoes_origem_ipv4'] == ['ip','regiao','dia']
        assert a['tipo_ip_declarado'] == 'BLOB' and a['bytes_esperados_ipv4'] == 4
        assert a['indices_origem_regiao_dia'] == ['idx_presenca']
        assert not a['tem_chave_ip_origem_em_portas']
        with closing(conectar(banco)) as c, c:
            c.execute('DROP INDEX idx_presenca')
        b = cobertura.inspecionar_servicos_sqlite(raiz)
        assert not b['origem_ipv4_consultavel_em_teoria']
        assert b['dimensoes_origem_ipv4'] == a['dimensoes_origem_ipv4']

