from ipaddress import AddressValueError
from pathlib import Path

import pandas as pd
import pytest

from cloud_telescope.osaka_ipv4.auditoria import (
    _esquema_origens, _prova_arquivos, avaliar_integridade_diaria, ipv4_para_blob,
)


def test_bytes_do_parametro_coincidem_com_decoder_ipv4_historico(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / 'scripts'))
    from extrair_metricas_regionais import campos_ipv4

    quadro = bytearray(20)
    quadro[0] = 0x45
    quadro[9] = 1
    quadro[12:16] = bytes.fromhex('c0000201')
    quadro[16:20] = bytes.fromhex('c6336402')
    ip, protocolo, porta, _ = campos_ipv4(quadro,101)
    assert ipv4_para_blob('192.0.2.1') == ip == b'\xc0\x00\x02\x01'
    assert isinstance(ipv4_para_blob('192.0.2.1'),bytes)
    assert protocolo == 'ICMP' and porta == -1
    with pytest.raises(AddressValueError):
        ipv4_para_blob('2001:db8::1')


def test_estados_preservam_sem_sensor_e_evidencia_contraditoria():
    colunas = [
        'data_utc','sensores','sensores_fase21','ips_distintos_regionais','ips_distintos_fase21','ips_distintos_legado',
        'pacotes_ipv4_regionais','pacotes_ipv4_independentes','ips_b1_regionais','ips_b1_independentes',
        'n_linhas_ip','n_chaves_invalidas',
    ]
    t = pd.DataFrame([
        ('2024-01-01',2,2,3,3,3,10,10,1,1,3,0),
        ('2024-01-02',2,2,3,3,3,10,11,1,1,3,0),
        ('2024-01-03',None,None,None,None,None,None,None,None,None,None,None),
        ('2024-01-04',None,None,1,None,None,1,None,0,None,1,0),
        ('2024-01-05',2,2,3,3,3,10,10,1,None,3,0),
    ],columns=colunas)
    a = avaliar_integridade_diaria(t,True)
    assert a.ausencia_pode_ser_zero.to_list() == [True,False,False,False,False]
    assert a.justificativa.to_list() == [
        'ipv4_decodificado_indexado_com_exposicao','indice_nao_verificado','sem_sensor_identificado',
        'presencas_sem_sensor_inconsistentes','indice_nao_verificado',
    ]
    assert not avaliar_integridade_diaria(t,False).observacao_valida.any()
    with pytest.raises(ValueError,match='dia repetido'):
        avaliar_integridade_diaria(pd.concat([t,t]),True)


def test_chaves_fisicas_e_cardinalidade_arquivo():
    a = {'colunas':[{'nome':'ip','tipo':'BLOB'},{'nome':'prefixo24','tipo':'BLOB'}]}
    esquema = {
        'ip_regiao_dia':{**a,'chave_primaria':['ip','regiao','dia']},
        'ip_regiao':{**a,'chave_primaria':['ip','regiao']},
    }
    _esquema_origens(esquema)
    esquema['ip_regiao']['chave_primaria'] = ['ip','dia']
    with pytest.raises(ValueError,match='ip_regiao'):
        _esquema_origens(esquema)
    reg = pd.DataFrame({
        'arquivo':['a'],'status':['ok'],'pacotes_lidos':[10],'pacotes_ipv4':[10],'pacotes_sem_classe':[0],
    })
    ind = pd.DataFrame({'arquivo':['a'],'status':['ok'],'pacotes':[10],'ipv4':[10],'ipv6':[0]})
    assert _prova_arquivos(reg,ind)['todos_conciliados']
    reg['pacotes_sem_classe'] = 1
    assert not _prova_arquivos(reg,ind)['todos_conciliados']

