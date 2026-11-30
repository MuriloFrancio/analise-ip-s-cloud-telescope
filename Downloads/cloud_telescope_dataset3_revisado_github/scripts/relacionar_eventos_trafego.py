#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Integra Dataset B com series regionais e por porta do Cloud Telescope.

Distingue correspondencia documental de porta de comparacao temporal contextual.
Computa efeito de mudanca de medianas log1p, controles placebo do mesmo mes,
e indicadores de cobertura. NAO usa um corte arbitrario de "2x = pico".

Banco regional.sqlite e consultado em SOMENTE LEITURA. Nenhum PCAP e reprocessado.
Isolation Forest nao e treinado aqui: scores existentes sao apenas enriquecimento opcional.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd

try:
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
except ImportError:
    plt = None


COLUNAS_EVENTOS = {'evento_id', 'categoria', 'data_referencia', 'tipo_data_referencia'}
COLUNAS_INDICADORES = {'evento_id', 'tipo_indicador', 'protocolo', 'porta', 'forca_associacao', 'fonte_id'}


def ler_dataset_b(pasta: Path):
    efile = pasta / 'eventos.csv'
    ifile = pasta / 'eventos_indicadores.csv'
    if not efile.is_file() or not ifile.is_file():
        raise FileNotFoundError('Faltam eventos.csv ou eventos_indicadores.csv em ' + str(pasta))
    eventos = pd.read_csv(efile, dtype=str, keep_default_na=False, encoding='utf-8-sig')
    indicadores = pd.read_csv(ifile, dtype=str, keep_default_na=False, encoding='utf-8-sig')
    if COLUNAS_EVENTOS - set(eventos.columns):
        raise ValueError('Campos ausentes em eventos.csv: ' + str(sorted(COLUNAS_EVENTOS - set(eventos.columns))))
    if COLUNAS_INDICADORES - set(indicadores.columns):
        raise ValueError('Campos ausentes em eventos_indicadores.csv')
    if eventos.evento_id.duplicated().any() or (eventos.evento_id == '').any():
        raise ValueError('IDs de evento repetidos ou vazios')
    if (~indicadores.evento_id.isin(eventos.evento_id)).any():
        raise ValueError('Indicador referencia evento inexistente')
    for dcol in ('data_referencia', 'data_ocorrencia', 'data_divulgacao', 'data_disponibilidade_publica'):
        if dcol in eventos:
            valido = eventos[dcol].ne('')
            if valido.any():
                pd.to_datetime(eventos.loc[valido, dcol], format='%Y-%m-%d', errors='raise')
    return eventos, indicadores


def portas_documentadas(indicadores):
    """Retorna portas explicitamente informadas; nao deduz portas por nome de produto."""
    pares = defaultdict(list)
    for r in indicadores.itertuples(index=False):
        porta_bruta = str(r.porta).strip()
        proto = str(r.protocolo).strip().upper()
        if not porta_bruta or str(r.tipo_indicador).strip()!='porta_servico':
            continue
        try:
            pn = float(porta_bruta)
            n = int(pn)
        except (TypeError, ValueError):
            raise ValueError(f'Porta invalida no indicador {r.evento_id}: {porta_bruta}')
        if proto not in {'TCP', 'UDP'} or pn != n or not (0 <= n <= 65535):
            raise ValueError(f'Porta/protocolo invalido no indicador {r.evento_id}: {proto}/{porta_bruta}')
        if not str(r.fonte_id).strip():
            raise ValueError(f'Indicador sem fonte para {r.evento_id}: {proto}/{n}')
        par = {'protocolo': proto, 'porta': n,
               'forca_associacao': str(r.forca_associacao), 'fonte_id_indicador': str(r.fonte_id)}
        if par not in pares[str(r.evento_id)]:
            pares[str(r.evento_id)].append(par)
    return dict(pares)


def carregar_banco(banco: Path, inicio: str, fim: str, portas: set[tuple[str, int]]):
    """Agrega series do banco; le portas especificas em uma unica consulta."""
    if not banco.is_file():
        raise FileNotFoundError(f'Banco nao encontrado: {banco}')
    with closing(sqlite3.connect(banco.resolve().as_uri() + '?mode=ro', uri=True, timeout=180)) as c:
        c.execute('PRAGMA query_only=ON')
        c.execute('PRAGMA temp_store=FILE')
        tabelas = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        requeridas = {'diario', 'sensor_dia', 'portas_diarias'}
        if not requeridas.issubset(tabelas):
            raise ValueError('Banco regional incompatível; faltam ' + ','.join(sorted(requeridas-tabelas)))
        regional = pd.read_sql_query('''SELECT regiao, dia AS data_utc,
            SUM(pacotes) AS pacotes, SUM(tcp) AS tcp, SUM(udp) AS udp, SUM(icmp) AS icmp
            FROM diario WHERE dia >= ? AND dia <= ? GROUP BY regiao,dia''', c, params=(inicio, fim))
        sens = pd.read_sql_query('''SELECT regiao, dia AS data_utc,
            COUNT(DISTINCT sensor) AS sensores
            FROM sensor_dia WHERE dia >= ? AND dia <= ? GROUP BY regiao,dia''', c, params=(inicio, fim))
        partes = []
        for proto in ('TCP', 'UDP'):
            ps = sorted(n for p, n in portas if p == proto)
            if not ps:
                continue
            marks = ','.join('?' for _ in ps)
            sql = f'''SELECT regiao, dia AS data_utc, protocolo, porta, SUM(pacotes) AS pacotes
                FROM portas_diarias WHERE dia>=? AND dia<=? AND protocolo=? AND porta IN ({marks})
                GROUP BY regiao,dia,protocolo,porta'''
            partes.append(pd.read_sql_query(sql, c, params=(inicio, fim, proto, *ps)))
    por_porta = pd.concat(partes, ignore_index=True) if partes else pd.DataFrame(
        columns=['regiao', 'data_utc', 'protocolo', 'porta', 'pacotes'])
    return regional, sens, por_porta


def criar_series(regional, sensores, por_porta, inicio, fim, pares):
    """Regiao-dia sem cobertura: NaN; sem atividade na porta mas com sensor: 0."""
    for df in (regional, sensores, por_porta):
        if not df.empty:
            df['data_utc'] = pd.to_datetime(df['data_utc'], format='%Y-%m-%d', errors='raise')
    keys = ['regiao', 'data_utc']
    if regional.duplicated(keys).any() or sensores.duplicated(keys).any():
        raise ValueError('Duplicidade region-dia no agregado')
    sem_sensor = regional.merge(sensores[keys], on=keys, how='left', indicator=True)
    pacotes_sem_sensor = int(sem_sensor.loc[sem_sensor._merge=='left_only', 'pacotes'].sum())
    if pacotes_sem_sensor:
        raise ValueError(f'{pacotes_sem_sensor} pacotes nao tem sensor-dia correspondente; auditar banco')
    regioes = sorted(set(regional.regiao).union(sensores.regiao))
    if not regioes:
        raise ValueError('Nenhuma regiao encontrada no intervalo')
    dias = pd.date_range(inicio, fim, freq='D')
    grade = pd.MultiIndex.from_product([regioes, dias], names=keys).to_frame(index=False)
    d = grade.merge(sensores, on=keys, how='left', validate='one_to_one')
    d = d.merge(regional, on=keys, how='left', validate='one_to_one')
    d['cobertura'] = d.sensores.notna() & (d.sensores > 0)
    for col in ['pacotes','tcp','udp','icmp']:
        d.loc[d.cobertura, col] = d.loc[d.cobertura,col].fillna(0)
        d.loc[~d.cobertura, col] = np.nan
    d['taxa_sensor'] = d.pacotes / d.sensores
    d['escopo'] = 'REGIONAL_TOTAL'
    regionais = d.copy()

    todos = [regionais]
    for proto, porta in sorted(pares):
        filtro = por_porta[(por_porta.protocolo==proto)&(por_porta.porta==porta)]
        fil = filtro[['regiao','data_utc','pacotes']].rename(columns={'pacotes':'pacotes_porta'})
        dporta = d[keys+['sensores','cobertura']].merge(fil, on=keys, how='left', validate='one_to_one')
        dporta.loc[dporta.cobertura, 'pacotes_porta'] = dporta.loc[dporta.cobertura, 'pacotes_porta'].fillna(0)
        dporta.loc[~dporta.cobertura, 'pacotes_porta'] = np.nan
        dporta['pacotes'] = dporta.pacotes_porta
        dporta['taxa_sensor'] = dporta.pacotes / dporta.sensores
        dporta['protocolo'] = proto
        dporta['porta'] = porta
        dporta['escopo'] = f'{proto}/{porta}'
        todos.append(dporta[keys+['sensores','cobertura','pacotes','taxa_sensor','escopo']])
    series_regionais = pd.concat(todos, ignore_index=True)
    # Soma pacotes/sensores dos registros observados no dia, nao media simples das regioes.
    glob = series_regionais.groupby(['escopo','data_utc'], as_index=False).agg(
        pacotes=('pacotes',lambda x:x.sum(min_count=1)),
        sensores=('sensores','sum'),
        regioes_observadas=('cobertura','sum'))
    glob['taxa_sensor'] = np.where(glob.sensores>0, glob.pacotes/glob.sensores, np.nan)
    glob['cobertura_regioes_fracao'] = glob.regioes_observadas / len(regioes)
    return series_regionais, glob, {'regioes':len(regioes),
        'regiao_dias_com_sensor':int(regionais.cobertura.sum()),
        'regiao_dias_sem_sensor':int((~regionais.cobertura).sum()),
        'pacotes_sem_sensor_dia':pacotes_sem_sensor}


def medir_janela(serie, centro: pd.Timestamp, w: int, inicio:pd.Timestamp, fim:pd.Timestamp):
    """Median(log1p(taxa)) posterior - anterior, dias UTC; exclui o dia do evento.
    Exige intervalo calendario integral e >=1 sensor em cada um dos 2w dias.
    Sem cobertura != zero. O efeito exige dias completos para comparacao limpa.
    """
    n = serie.set_index('data_utc')['taxa_sensor']
    c = serie.set_index('data_utc')['regioes_observadas'] if 'regioes_observadas' in serie else None
    pre = pd.date_range(centro-pd.Timedelta(days=w),centro-pd.Timedelta(days=1))
    pos = pd.date_range(centro+pd.Timedelta(days=1),centro+pd.Timedelta(days=w))
    if pre[0]<inicio or pos[-1]>fim:
        return {'status':'fora_intervalo','dias_antes':0,'dias_depois':0,
                'mediana_taxa_antes':np.nan,'mediana_taxa_depois':np.nan,
                'razao_medianas':np.nan,'diferenca_taxas':np.nan,'efeito_log':np.nan,
                'cobertura_media_antes':np.nan,'cobertura_media_depois':np.nan}
    pre_vals = n.reindex(pre).astype(float)
    pos_vals = n.reindex(pos).astype(float)
    na = int(pre_vals.notna().sum()); nd = int(pos_vals.notna().sum())
    completo = (na==w and nd==w)
    old = float(pre_vals.median()) if na else np.nan
    new = float(pos_vals.median()) if nd else np.nan
    medratio = new/old if na and nd and old>0 else np.nan
    eff = float(np.median(np.log1p(pos_vals.dropna()))-np.median(np.log1p(pre_vals.dropna()))) if na and nd else np.nan
    ret = {'status':'completa' if completo else 'cobertura_incompleta',
            'dias_antes':na,'dias_depois':nd,
            'mediana_taxa_antes':old,'mediana_taxa_depois':new,
            'razao_medianas':medratio,'diferenca_taxas':new-old if na and nd else np.nan,
            'efeito_log':eff if completo else np.nan,
            'cobertura_media_antes':np.nan,'cobertura_media_depois':np.nan}
    if c is not None:
        ret['cobertura_media_antes'] = float(c.reindex(pre).mean())
        ret['cobertura_media_depois'] = float(c.reindex(pos).mean())
    return ret


def controles_mesmo_mes(serie, evento:pd.Timestamp, janela:int, ini:pd.Timestamp, fim:pd.Timestamp):
    """Datas placebo: MESMO MES, nao sobrepostas a janela do evento.
    Todas as referencias elegiveis (enumeracao); NAO tratadas como independentes.
    """
    primeiro = max(ini+pd.Timedelta(days=janela), evento.replace(day=1))
    ultimo_mes = evento + pd.offsets.MonthEnd(0)
    ultimo = min(fim-pd.Timedelta(days=janela),ultimo_mes)
    if primeiro>ultimo: return []
    out=[]
    for centro in pd.date_range(primeiro,ultimo,freq='D'):
        if abs((centro-evento).days)<=2*janela:
            # janela de controle nao toca nenhuma observacao antes/depois do evento
            continue
        m = medir_janela(serie,centro,janela,ini,fim)
        if m['status']!='completa':continue
        out.append({'data_placebo':centro.strftime('%Y-%m-%d'),'efeito_log_placebo':m['efeito_log'],
                    'cobertura_media_antes':m['cobertura_media_antes'],
                    'cobertura_media_depois':m['cobertura_media_depois']})
    return out


def carregar_scores(raiz:Path|None):
    cache={}
    if raiz is None:return cache
    for nivel in ('global','servicos'):
        path=raiz/nivel/'modelo'/'pontuacoes.csv'
        if path.is_file():
            data=pd.read_csv(path,encoding='utf-8-sig',low_memory=False)
            if {'data_utc','pontuacao_anomalia'}.issubset(data.columns):
                data['data_utc']=pd.to_datetime(data.data_utc)
                cache[nivel]=data
    return cache


def score_evento(scores,scope,ini,fim):
    nivel='global' if scope=='REGIONAL_TOTAL' else 'servicos'
    df=scores.get(nivel)
    if df is None:return {'score_if_max_apos':np.nan,'observacoes_if_apos':0,'score_disponivel':False,'score_observacoes_treino':0,'score_observacoes_validacao':0,'score_observacoes_teste':0}
    mask=df.data_utc.between(ini,fim)
    if scope!='REGIONAL_TOTAL':
        proto,porta=scope.split('/')
        if not {'protocolo','porta'}.issubset(df.columns):
            return {'score_if_max_apos':np.nan,'observacoes_if_apos':0,'score_disponivel':False,'score_observacoes_treino':0,'score_observacoes_validacao':0,'score_observacoes_teste':0}
        mask&=(df.protocolo==proto)&(pd.to_numeric(df.porta,errors='coerce')==int(porta))
    vals=pd.to_numeric(df.loc[mask,'pontuacao_anomalia'],errors='coerce').dropna()
    particoes = df.loc[mask,'particao'].astype(str).value_counts().to_dict() if 'particao' in df else {}
    return {'score_if_max_apos':float(vals.max()) if len(vals) else np.nan,
            'observacoes_if_apos':int(len(vals)),'score_disponivel':bool(len(vals)),
            'score_observacoes_treino':int(particoes.get('treino',0)),
            'score_observacoes_validacao':int(particoes.get('validacao',0)),
            'score_observacoes_teste':int(particoes.get('teste',0))}


def analisar(eventos, indicadores, series_reg, series_global, inicio, fim, janelas, scores=None):
    inip, fimp = pd.Timestamp(inicio),pd.Timestamp(fim)
    vinc = portas_documentadas(indicadores)
    scores = scores or {}
    # Preparacao dicionarios para evitar filtragens repetidas
    globais = {nome:d.sort_values('data_utc').copy() for nome,d in series_global.groupby('escopo')}
    regionais = {(esc,reg):d.sort_values('data_utc').copy() for (esc,reg),d in series_reg.groupby(['escopo','regiao'])}
    report=[]; regiones=[]; controles=[]; exemplos=[]
    for evento in eventos.itertuples(index=False):
        eid=str(evento.evento_id);e_date=pd.Timestamp(evento.data_referencia)
        technical=vinc.get(eid,[])
        escopos=technical if technical else [None]
        for indicador in escopos:
            if indicador:
                scope=f"{indicador['protocolo']}/{indicador['porta']}"
                modalidade='porta_documentada'
                associacao=indicador['forca_associacao']
                fonte=indicador['fonte_id_indicador']
            else:
                scope='REGIONAL_TOTAL'
                modalidade='contexto_temporal_sem_porta'
                associacao='sem_mapeamento_de_porta'
                fonte=''
            serie=globais[scope]
            for w in janelas:
                med=medir_janela(serie,e_date,w,inip,fimp)
                ps=controles_mesmo_mes(serie,e_date,w,inip,fimp)
                efeitos=np.array([p['efeito_log_placebo'] for p in ps],dtype=float)
                ponto=med['efeito_log']
                if med['status']=='completa' and len(efeitos):
                    # Percentil ordinal = posicao relativa no conjunto de datas placebo,
                    # nao p-value confirmatorio, controles se sobrepoem no tempo.
                    percentil=(np.sum(efeitos<ponto)+0.5*np.sum(efeitos==ponto))/len(efeitos)*100
                    fr_ge=float(np.mean(efeitos>=ponto))
                    percentil_mod=(np.sum(np.abs(efeitos)<abs(ponto))+
                                   .5*np.sum(np.abs(efeitos)==abs(ponto)))/len(efeitos)*100
                    fr_mod_ge=float(np.mean(np.abs(efeitos)>=abs(ponto)))
                else:
                    percentil=np.nan;fr_ge=np.nan;percentil_mod=np.nan;fr_mod_ge=np.nan
                fimpos=e_date+pd.Timedelta(days=w)
                dia_proprio=serie[serie.data_utc==e_date]
                taxa_dia=float(dia_proprio.taxa_sensor.iloc[0]) if len(dia_proprio) else np.nan
                pac_dia=float(dia_proprio.pacotes.iloc[0]) if len(dia_proprio) else np.nan
                pub=str(getattr(evento,'data_disponibilidade_publica','')).strip()
                disp='nao_apurado' if not pub else ('sim' if pd.Timestamp(pub)<=e_date else 'nao')
                sco=score_evento(scores,scope,e_date+pd.Timedelta(days=1),fimpos)
                row={'evento_id':eid,'categoria':str(evento.categoria),
                     'titulo':str(getattr(evento,'titulo','')),
                     'data_evento':str(e_date.date()),'tipo_data_referencia':str(evento.tipo_data_referencia),
                     'data_disponibilidade_publica':pub,'disponivel_publicamente_no_dia':disp,
                     'pacotes_no_dia_evento':pac_dia,'taxa_no_dia_evento':taxa_dia,
                     'modalidade':modalidade,'escopo_trafego':scope,
                     'forca_associacao':associacao,'fonte_indicador':fonte,
                     'janela_dias':w,**med,
                     'n_controles_mesmo_mes':len(efeitos),'percentil_vs_placebo':percentil,
                     'fracao_placebos_maior_igual':fr_ge,
                     'percentil_modulo_vs_placebo':percentil_mod,
                     'fracao_placebos_modulo_maior_igual':fr_mod_ge,
                     'sentido_variacao':('aumento' if np.isfinite(ponto) and ponto>0 else
                        'queda' if np.isfinite(ponto) and ponto<0 else
                        'sem_mudanca' if np.isfinite(ponto) else 'nao_avaliavel'),
                     **sco,
                     'nota':'Comparacao temporal exploratoria; geografia do evento NAO e AWS de destino.'}
                report.append(row)
                for c in ps:
                    controles.append({'evento_id':eid,'escopo_trafego':scope,'janela_dias':w,**c})
                for (s,reg),serie_r in regionais.items():
                    if s!=scope:continue
                    val=medir_janela(serie_r,e_date,w,inip,fimp)
                    regiones.append({'evento_id':eid,'categoria':str(evento.categoria),
                                    'data_evento':str(e_date.date()),'regiao':reg,'escopo_trafego':scope,
                                    'janela_dias':w,'modalidade':modalidade,**val})
                if w==max(janelas):
                    trecho=serie[serie.data_utc.between(e_date-pd.Timedelta(days=w),e_date+pd.Timedelta(days=w))].copy()
                    trecho['evento_id']=eid;trecho['data_evento']=str(e_date.date());trecho['modalidade']=modalidade
                    exemplos.append(trecho)
    res=pd.DataFrame(report);regs=pd.DataFrame(regiones);ctrl=pd.DataFrame(controles)
    tra=pd.concat(exemplos,ignore_index=True) if exemplos else pd.DataFrame()
    return res,regs,ctrl,tra


def plotar(res,tra,controles,saida,janela_principal):
    if plt is None or tra.empty:
        return []
    folder=saida/'graficos';folder.mkdir(exist_ok=True)
    created=[]
    # Somente duas portas documentadas. Os graficos refletem dados reais no computador do usuario.
    for r in res[(res.janela_dias==janela_principal)&(res.modalidade=='porta_documentada')].itertuples(index=False):
        dados=tra[(tra.evento_id==r.evento_id)&(tra.escopo==r.escopo_trafego)].sort_values('data_utc')
        if dados.empty:continue
        fig,ax=plt.subplots(figsize=(10,4))
        ax.plot(dados.data_utc,dados.taxa_sensor,marker='o',ms=3,label='Pacotes/sensor observado')
        ax.axvline(pd.Timestamp(r.data_evento),linestyle='--',label='Data de referencia do evento')
        ax.set(title=f'{r.evento_id} · {r.escopo_trafego}',xlabel='Dia UTC',ylabel='Pacotes / sensor observado')
        ax.grid(alpha=.2);ax.legend(fontsize=8);fig.autofmt_xdate();fig.tight_layout()
        path=folder/f'serie_{r.evento_id}.png';fig.savefig(path,dpi=140);plt.close(fig);created.append(str(path))
        placebo=controles[(controles.evento_id==r.evento_id)&(controles.escopo_trafego==r.escopo_trafego)&(controles.janela_dias==janela_principal)]
        if not placebo.empty and np.isfinite(r.efeito_log):
            fig,ax=plt.subplots(figsize=(8,4))
            ax.hist(placebo.efeito_log_placebo.dropna(),bins=min(15,max(3,len(placebo))))
            ax.axvline(r.efeito_log,linestyle='--',label='Variacao observada no evento')
            ax.set(title=f'Variacoes nas datas placebo do mes · {r.evento_id}',xlabel='Diferença nas medianas log(1 + taxa)',ylabel='Datas placebo')
            ax.legend(fontsize=8);fig.tight_layout()
            path=folder/f'placebos_{r.evento_id}.png';fig.savefig(path,dpi=140);plt.close(fig);created.append(str(path))
    # Grafico unico para mostrar todas as categorias sem escolher apenas eventos com efeito.
    base=res[res.janela_dias==janela_principal].sort_values('efeito_log')
    base=base[np.isfinite(base.efeito_log)]
    if len(base):
        fig,ax=plt.subplots(figsize=(10,max(5,len(base)*0.34)))
        labels=[f'{e} ({cat})' for e,cat in zip(base.evento_id,base.categoria)]
        ax.barh(labels,base.efeito_log)
        ax.axvline(0,linestyle='--',color='gray')
        ax.set(xlabel='Mediana log(1 + taxa) posterior - anterior',
               title=f'Variações temporais exploratórias (janela ±{janela_principal} dias)')
        ax.tick_params(axis='y',labelsize=8);fig.tight_layout()
        path=folder/'visao_geral_eventos.png';fig.savefig(path,dpi=140);plt.close(fig);created.append(str(path))
    return created


def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--eventos',type=Path,default=Path('dados_externos/dataset_b_v01'))
    a.add_argument('--banco',type=Path,default=Path('outputs/analise_regional/regional.sqlite'))
    a.add_argument('--saida',type=Path,default=Path('outputs/integracao_eventos/experimento_01'))
    a.add_argument('--inicio',default='2023-10-01')
    a.add_argument('--fim',default='2024-03-04')
    a.add_argument('--janelas',default='3,7,14',help='Dias anteriores e posteriores, sem incluir dia do evento')
    a.add_argument('--janela-principal',type=int,default=7)
    a.add_argument('--exp4',type=Path,default=None,help='Opcional: pasta outputs/experimento_04/completo')
    args=a.parse_args()
    janelas=sorted({int(x.strip()) for x in args.janelas.split(',') if x.strip()})
    if not janelas or any(x<1 or x>30 for x in janelas):a.error('Janelas devem ser positivas e ate 30 dias')
    if args.janela_principal not in janelas:a.error('--janela-principal precisa constar em --janelas')
    if not args.inicio < args.fim:a.error('Intervalo incorreto')
    args.saida.mkdir(parents=True,exist_ok=True)
    eventos,indicadores=ler_dataset_b(args.eventos)
    documentadas=portas_documentadas(indicadores)
    pares={(p['protocolo'],p['porta']) for e in documentadas.values() for p in e}
    reg,sens,port=carregar_banco(args.banco,args.inicio,args.fim,pares)
    regseries,globseries,auditoria=criar_series(reg,sens,port,args.inicio,args.fim,pares)
    scores=carregar_scores(args.exp4)
    resumo,regional,controles,serie=analisar(eventos,indicadores,regseries,globseries,args.inicio,args.fim,janelas,scores)
    quadro=resumo[['evento_id','categoria','data_evento','modalidade','escopo_trafego',
       'janela_dias','status','efeito_log','razao_medianas','n_controles_mesmo_mes',
       'percentil_modulo_vs_placebo','sentido_variacao']].copy()
    for name,df in [('quadro_sensibilidade.csv',quadro),('resumo_por_evento.csv',resumo),('resultados_por_regiao.csv',regional),
                    ('controles_placebo.csv',controles),('series_dos_eventos.csv',serie)]:
        df.to_csv(args.saida/name,index=False,encoding='utf-8-sig')
    refer=resumo[resumo.janela_dias==args.janela_principal]
    base_sem_porta=refer[refer.modalidade!='porta_documentada'][['evento_id','categoria','data_evento','modalidade']]
    base_sem_porta.to_csv(args.saida/'eventos_sem_porta.csv',index=False,encoding='utf-8-sig')
    imagens=plotar(resumo,serie,controles,args.saida,args.janela_principal)
    out={'dataset_b_eventos':int(len(eventos)), 'eventos_com_porta_documentada':len(documentadas),
         'eventos_comparados_contextualmente':int(len(eventos)-len(documentadas)),
         'pares_proto_porta_documentados':[f'{p}/{n}' for p,n in sorted(pares)],
         'intervalo':[args.inicio,args.fim],'janelas_dias':janelas,
         'janela_principal':args.janela_principal,'resumo_linhas':int(len(resumo)),
         'resultados_regiao_linhas':int(len(regional)),
         'comparacoes_com_janela_completa_na_principal':int((refer.status=='completa').sum()),
         'avaliacoes_com_placebos_na_principal':int(((refer.status=='completa')&(refer.n_controles_mesmo_mes>0)).sum()),
         'metrica':'mediana(log1p(pacotes/sensor-dia)) pos - pre',
         'metodo_controle':'datas do mesmo mes, janelas disjuntas da do evento, sem assumir independência',
         'estatistica':'percentil/ranking descritivo, NAO p-value inferencial',
         'cobertura':auditoria,'graficos_gerados':len(imagens),
         'scores_if_opcionais':list(scores.keys()),
         'atencao':[ 'Nenhum evento e usado como rotulo de treino.','Contexto geográfico do evento nao determina regiao AWS.',
                     'As datas placebo nao sao garantia de ausencia de outros eventos.',
                     'Porta configuravel e vinculacao de servico, nao exclusividade da CVE.',
                     'Regioes e sensores mudam de cobertura; taxas nao sao ajustadas por horas de exposicao.',
                     'As 3 janelas sao analise de sensibilidade predefinida; nao escolher apenas a que der maior efeito.']}
    (args.saida/'resumo_integracao.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(out,ensure_ascii=False,indent=2))
    print('Arquivos gerados em:',args.saida)


if __name__=='__main__':
    main()
