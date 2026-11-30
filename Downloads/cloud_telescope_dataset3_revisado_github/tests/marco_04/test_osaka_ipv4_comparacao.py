import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
import pytest

from cloud_telescope.osaka_ipv4 import comparacao as m


ANCORA = pd.Timestamp("2024-01-11")
ALTERNATIVA = ANCORA - pd.Timedelta(days=1)


def _iso(d):
    return d.date().isoformat()


def _d(n):
    return ANCORA + pd.Timedelta(days=n)


@pytest.fixture
def planejamento():
    with TemporaryDirectory() as temp:
        pasta = Path(temp)
        h = {
            "evento_id": "CASO_SINTETICO", "regiao_aws_destino": "ap-northeast-3", "escopo": "TOTAL",
            "ancora_utc_convencional": _iso(ANCORA), "alternativa_fuso_utc": _iso(ALTERNATIVA),
            "medida": "proporcao_de_dias_com_ipv4_pos_menos_pre", "direcao": "bilateral",
            "periodo_pre_utc": [_iso(_d(-7)), _iso(_d(-1))], "periodo_pos_utc": [_iso(_d(1)), _iso(_d(7))],
            "janelas_dias": list(m.HORIZONTES),
        }
        linhas = []
        for tipo, ancora, outra_ancora in (
            ("primaria", ANCORA, ALTERNATIVA), ("sensibilidade_de_fuso", ALTERNATIVA, ANCORA),
        ):
            for w in m.HORIZONTES:
                for lag in sorted(m.DESLOCAMENTOS):
                    centro = ancora + pd.Timedelta(days=lag)
                    sobrepoe = abs(lag) <= 2 * w
                    sobrepoe_outra = abs((centro - outra_ancora).days) <= 2 * w
                    completa = not (w == 7 and lag == -42)
                    linhas.append({
                        "data_utc": _iso(centro), "deslocamento_dias": lag,
                        "janela_completa_com_centro": completa, "sobrepoe_janela_focal": sobrepoe,
                        "sobrepoe_janela_outra_ancora_propria": sobrepoe_outra,
                        "centro_elegivel": completa and not sobrepoe and not sobrepoe_outra,
                        "evento_id": h["evento_id"], "regiao_aws": h["regiao_aws_destino"],
                        "janela_dias": w, "ancora_utc": _iso(ancora), "tipo_ancora": tipo,
                        "fonte_disponibilidade": "exposicao_total_destino",
                    })
        (pasta / m.HIPOTESES).write_text(json.dumps([h]), encoding="utf-8")
        pd.DataFrame(linhas).to_csv(pasta / m.PLACEBOS, index=False, encoding="utf-8-sig")
        (pasta / m.MANIFESTO).write_text(json.dumps({"saidas_sha256": {
            nome: m._sha(pasta / nome) for nome in (m.HIPOTESES, m.PLACEBOS)
        }}), encoding="utf-8")
        yield pasta


def _diario():
    datas = pd.date_range("2023-10-01", "2024-03-04", freq="D")
    return pd.DataFrame({
        "data_utc": datas, "estado_presenca": m.AUSENCIA,
        "presente": pd.array([0] * len(datas), dtype="Int64"),
        "registro_ip_indice": pd.array([False] * len(datas), dtype="boolean"),
        "regiao": "ap-northeast-3", "escopo": "TOTAL",
    })


def _presencas(diario, offsets):
    alvo = diario.data_utc.isin([_d(d) for d in offsets])
    diario.loc[alvo, "estado_presenca"] = m.PRESENCA
    diario.loc[alvo, "presente"] = 1
    diario.loc[alvo, "registro_ip_indice"] = True


def _primario(efeitos):
    return efeitos.set_index(["tipo_ancora", "janela_dias"]).loc[("primaria", 7)]


def test_respeita_denominador_centro_fuso_e_ordem_congelada(planejamento):
    diario = _diario()
    _presencas(diario, [-1, 0, 1, 2, 3])
    efeitos, placebos, mensal, resumo = m.comparar_presenca(diario, planejamento)
    prim = _primario(efeitos)
    fuso = efeitos.set_index(["tipo_ancora", "janela_dias"]).loc[("sensibilidade_de_fuso", 7)]
    assert efeitos.janela_dias.to_list() == [7, 3, 14, 7, 3, 14]
    assert (prim.n_pre_esperados, prim.n_pos_esperados) == (7, 7)
    assert (prim.n_pre_presentes, prim.n_pos_presentes, prim.estado_centro) == (1, 3, m.PRESENCA)
    assert prim.delta == pytest.approx(2 / 7)
    assert fuso.delta == pytest.approx(4 / 7)
    assert len(placebos) == 72
    assert mensal.n_dias_presentes.sum() == resumo["n_dias_presenca"] == 5
    assert resumo["n_presencas_validadas_janela_primaria_com_centro"] == 5
    assert resumo["primeira_presenca_utc"] == "2024-01-10"
    assert resumo["ultima_presenca_utc"] == "2024-01-14"


def test_placebo_planejado_inelegivel_nao_e_promovido(planejamento):
    diario = _diario()
    alvo = diario.data_utc.eq(_d(42))
    diario.loc[alvo, "estado_presenca"] = m.SEM_COBERTURA
    diario.loc[alvo, "presente"] = pd.NA
    efeitos, placebos, _, _ = m.comparar_presenca(diario, planejamento)
    c = placebos.loc[placebos.tipo_ancora.eq("primaria") & placebos.janela_dias.eq(7)].set_index("deslocamento_dias")
    assert c.loc[-42, "janela_completa_com_centro_real"]
    assert c.loc[-42, "estado_controle"] == "inelegivel_no_planejamento"
    assert pd.isna(c.loc[-42, "delta_placebo"])
    assert c.loc[42, "estado_controle"] == "janela_controle_incompleta"
    assert c.loc[35, "estado_controle"] == "janela_controle_incompleta"
    r = _primario(efeitos)
    assert (r.n_placebos_elegiveis_planejamento, r.n_placebos_distintos_validos) == (7, 5)
    assert r.n_placebos_janelas_disjuntas == 2


def test_registro_bruto_em_dia_sem_cobertura_nao_conta_como_presenca(planejamento):
    diario = _diario()
    alvo = diario.data_utc.eq(_d(3))
    diario.loc[alvo, "estado_presenca"] = m.SEM_COBERTURA
    diario.loc[alvo, "presente"] = pd.NA
    diario.loc[alvo, "registro_ip_indice"] = True
    efeitos, _, mensal, resumo = m.comparar_presenca(diario, planejamento)
    r = _primario(efeitos)
    assert (r.n_pos_presentes, r.n_pos_validados, r.n_pos_sem_cobertura) == (0, 6, 1)
    assert pd.isna(r.delta)
    assert resumo["n_dias_presenca"] == 0 and resumo["n_dias_registro_ip_indice"] == 1
    assert resumo["observacao_janela_primaria"] == "presenca_focal_indeterminada_por_cobertura"
    assert mensal.n_dias_registro_ip_indice.sum() == 1


def test_centro_sem_validacao_bloqueia_controles_mas_preserva_aritmetica(planejamento):
    diario = _diario().loc[lambda x: x.data_utc.ne(ANCORA)]
    efeitos, placebos, _, resumo = m.comparar_presenca(diario, planejamento)
    r = _primario(efeitos)
    assert r.delta == 0
    assert r.janela_completa_sem_centro and not r.janela_completa_com_centro_real
    assert r.n_placebos_distintos_validos == 0
    controles = placebos.loc[placebos.estado_controle.eq("janela_focal_incompleta")]
    assert len(controles) and controles.delta_janela_controle_validada.eq(0).all()
    assert controles.delta_placebo.isna().all()
    assert resumo["classificacao_temporal"] == "indeterminado"


def test_quantile_degenerado_e_descricao_de_ausencia_focal(planejamento):
    efeitos, _, _, resumo = m.comparar_presenca(_diario(), planejamento)
    r = _primario(efeitos)
    assert r.suporte_placebos and r.placebos_degenerados
    assert r.n_placebos_distintos_validos == 7
    assert r.n_efeitos_placebo_distintos == 1
    assert r.placebo_q10 == r.placebo_q90 == 0
    assert resumo["observacao_janela_primaria"] == "ausencia_validada_na_janela_primaria"
    assert resumo["classificacao_temporal"] == "indeterminado"
    assert resumo["motivos_classificacao"] == ["distribuicao_placebo_degenerada"]
    assert resumo["limita_hipotese_presenca_excepcional"]


def test_alteracao_fora_da_faixa_exige_sinal_nominal_estavel(planejamento):
    diario = _diario()
    _presencas(diario, [-25, 1, 2, 3, 4, 5])
    efeitos, _, _, resumo = m.comparar_presenca(diario, planejamento)
    assert _primario(efeitos).placebo_q90 < _primario(efeitos).delta
    assert resumo["classificacao_temporal"] == "alteracao_temporal_fora_da_faixa_com_sinal_estavel"
    assert resumo["estabilidade_dos_horizontes_nominais"]
    assert not resumo["associacao_especifica_demonstrada"]


def test_indicador_bool_aceito_e_contradicao_recusada(planejamento):
    diario = _diario()
    diario["presente"] = diario.presente.astype("boolean")
    m.comparar_presenca(diario, planejamento)
    diario.loc[diario.data_utc.eq(_d(1)), "presente"] = True
    with pytest.raises(ValueError, match="indicador binário"):
        m.comparar_presenca(diario, planejamento)


def test_hash_do_placebo_e_verificado(planejamento):
    caminho = planejamento / m.PLACEBOS
    caminho.write_bytes(caminho.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="Integridade"):
        m.comparar_presenca(_diario(), planejamento)

