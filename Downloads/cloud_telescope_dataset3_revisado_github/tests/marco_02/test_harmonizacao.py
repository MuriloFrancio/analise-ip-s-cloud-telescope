import numpy as np
import pandas as pd
import pytest

from cloud_telescope.deteccao.atributos import CHAVE, preparar_atributos, selecionar_colunas
from cloud_telescope.deteccao.harmonizacao import verificar_formulas, verificar_temporal
from cloud_telescope.deteccao.harmonizacao_formulas import conferir_hhi, referencia_independente


JANELAS = {'curta':7, 'curta_min':5, 'longa':15, 'longa_min':10}


def fontes_sinteticas():
    linhas = []
    diario = []
    portas = []
    for pos, data in enumerate(pd.date_range('2023-11-01', periods=18)):
        componentes = (60,20,10,10)
        if pos==12:
            componentes = (20,60,10,10)
        if pos==15:
            componentes = (80,0,10,10)
        observado = pos!=13
        contagem = (100,*componentes) if observado else (np.nan,)*5
        sensores = (2 if pos==12 else 1+pos%3) if observado else np.nan
        estado = 'observada' if observado else 'sem_registro'
        aux = {'regiao':'sa-east-1','data_utc':data,'cobertura':estado}
        diario.append({**aux,'ips_distintos':10 if observado else np.nan,
                       **{f'pacotes_{p}': n for p,n in zip(('total','tcp','udp','icmp','outros'),contagem,strict=True)}})
        portas_dia = dict(aux)
        for p,n in zip(('tcp','udp'),contagem[1:3],strict=True):
            positivo = observado and n>0
            portas_dia.update({f'pacotes_porta_{p}':n,f'hhi_{p}':.68 if positivo else np.nan,
                               f'portas_{p}_distintas':2 if positivo else 0,
                               f'participacao_top_porta_{p}':.8 if positivo else np.nan})
        portas.append(portas_dia)
        for escopo,n in zip(('TOTAL','TCP','UDP','ICMP','OUTROS','UDP/53'),(*contagem,0 if observado else np.nan),strict=True):
            linhas.append({**aux,'escopo':escopo,'pacotes':n,'sensores':sensores,'ips_distintos':10 if observado else np.nan,
                           'hhi_tcp':portas_dia['hhi_tcp'],'hhi_udp':portas_dia['hhi_udp']})
    return (pd.DataFrame(linhas).sort_values(CHAVE).reset_index(drop=True),
            pd.DataFrame(diario),pd.DataFrame(portas))


def test_formulas_lacuna_zero_e_uso_pelo_if():
    base,diario,portas = fontes_sinteticas()
    resultado = preparar_atributos(base,JANELAS)
    esperado,estados = referencia_independente(base,diario,portas,JANELAS)
    diagnostico = verificar_formulas(resultado,esperado)
    assert diagnostico.n_divergencias.eq(0).all()
    totais = resultado.loc[resultado.escopo.eq('TOTAL')].set_index('data_utc')
    dia = totais.loc[pd.Timestamp('2023-11-13')]
    assert dia.distancia_composicao == pytest.approx(.4)
    assert dia.log_ips_por_sensor == pytest.approx(np.log1p(5))
    logs = totais.loc['2023-11-06':'2023-11-12','log_taxa']
    assert dia.dispersao_log_7 == pytest.approx(logs.std(ddof=1))
    assert pd.isna(totais.loc['2023-11-05','dispersao_log_7'])
    assert pd.isna(totais.loc['2023-11-15','delta_log_dia'])
    servico = resultado.loc[resultado.escopo.eq('UDP/53')].set_index('data_utc')
    assert servico.loc['2023-11-15','participacao_escopo']==0
    assert pd.isna(servico.loc['2023-11-16','participacao_escopo'])
    assert estados.loc[(base.escopo.eq('UDP/53') & base.data_utc.eq('2023-11-16')),'participacao_escopo'].item()=='denominador_zero'
    assert 'distancia_composicao' not in selecionar_colunas('ABCD','TOTAL')
    assert 'log_ips_por_sensor' in selecionar_colunas('ABCD','TOTAL')


def test_prefixo_causal_e_invariantes_hhi():
    base,_,portas = fontes_sinteticas()
    resultado = preparar_atributos(base,JANELAS)
    assert verificar_temporal(base,resultado,JANELAS,['2023-11-10','2023-11-15']).n_divergencias.eq(0).all()
    conferir_hhi(portas)
    portas.loc[0,'hhi_tcp'] = .49
    with pytest.raises(ValueError,match='HHI'):
        conferir_hhi(portas)
