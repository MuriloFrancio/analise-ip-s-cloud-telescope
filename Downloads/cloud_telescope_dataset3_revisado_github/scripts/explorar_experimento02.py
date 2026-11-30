#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Analisa evidencias dos Experimentos 2 sem processar novamente PCAPs.

Unidade de pico: regiao AWS do sensor + dia UTC + protocolo + porta destino.
Os CSVs de entrada ja sao subconjuntos filtrados de observacoes; NAO devem
ser utilizados para estimar prevalencia total ou taxas de falsos positivos.
A exploracao nao configura treinamentos novos, nao consulta CVEs, e nao
atribui causa maliciosa aos picos sinalizados.

Uso no PowerShell (diretorio da raiz deste pacote):
  py scripts\\explorar_experimento02.py --entrada entradas --saida saidas

Dependencias: py -m pip install pandas numpy matplotlib
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

CHAVE = ['regiao','dia_utc','protocolo','porta']
OBRIGATORIOS = {
 'picos_portas.csv': set(CHAVE + ['particao','pacotes_porta','pacotes_sensor',
   'sensores','score_anomalia','pico_iforest','pico_estatistico','concordancia']),
 'top_50_anomalias_portas.csv': set(CHAVE + ['score_anomalia']),
 'casos_para_investigar.csv': {'regiao','dia_utc','pacotes','icmp','sensores_distintos','icmp_percentual'},
 'saltos_quantidade_sensores.csv': {'regiao','dia_utc','sensores_distintos',
                                    'mudanca_sensores_absoluta'}
}

def carregar(pasta:Path)->dict[str,pd.DataFrame]:
    arquivos={}
    for nome, colunas in OBRIGATORIOS.items():
        arq=pasta/nome
        if not arq.is_file():raise FileNotFoundError(f'Falta o arquivo {arq}')
        df=pd.read_csv(arq,encoding='utf-8-sig')
        faltantes=colunas-set(df.columns)
        if faltantes:raise ValueError(f'{nome}: faltam colunas {sorted(faltantes)}')
        df['dia_utc']=pd.to_datetime(df['dia_utc'],errors='raise')
        if df['dia_utc'].isna().any():raise ValueError(f'{nome}: data ausente')
        chave=CHAVE if 'porta' in df.columns else ['regiao','dia_utc']
        if df.duplicated(chave).any():raise ValueError(f'{nome}: chave duplicada {chave}')
        arquivos[nome]=df
    return arquivos

def guardar_csv(df:pd.DataFrame,saida:Path,nome:str):
    d=df.copy()
    for col in d.select_dtypes(include=['datetime64[ns]']).columns:
        d[col]=d[col].dt.strftime('%Y-%m-%d')
    d.to_csv(saida/nome,index=False,encoding='utf-8-sig')

def achar_sequencias(ml:pd.DataFrame)->pd.DataFrame:
    linhas=[]
    for (reg,pr,port),sub in ml.groupby(['regiao','protocolo','porta']):
        sub=sub.sort_values('dia_utc')
        separacao = (sub.dia_utc.diff().dt.days.fillna(999) != 1).cumsum()
        for _,corrida in sub.groupby(separacao):
            linhas.append({
                'regiao':reg,'protocolo':pr,'porta':int(port),'dias_consecutivos_sinalizados':len(corrida),
                'inicio':corrida.dia_utc.min(),'fim':corrida.dia_utc.max(),
                'pacotes_porta_soma_dias_sinalizados':int(corrida.pacotes_porta.sum()),
                'pontuacao_anomalia_max':float(corrida.score_anomalia.max())})
    cols=['regiao','protocolo','porta','dias_consecutivos_sinalizados','inicio','fim',
        'pacotes_porta_soma_dias_sinalizados','pontuacao_anomalia_max']
    if not linhas:return pd.DataFrame(columns=cols)
    return pd.DataFrame(linhas).sort_values(['dias_consecutivos_sinalizados','pacotes_porta_soma_dias_sinalizados'],ascending=False).reset_index(drop=True)

def tabelas(arquivos:dict)->dict[str,pd.DataFrame]:
    df=arquivos['picos_portas.csv'].copy()
    top=arquivos['top_50_anomalias_portas.csv'].copy()
    sensor=arquivos['saltos_quantidade_sensores.csv'].copy()
    icmp=arquivos['casos_para_investigar.csv'].copy()
    df['serie']=df.protocolo+'/'+df.porta.astype(str)
    if not (df.pico_iforest | df.pico_estatistico).all():
        raise ValueError('picos_portas.csv deveria incluir apenas a uniao de sinalizacoes')
    if not (df.concordancia == (df.pico_iforest & df.pico_estatistico)).all():
        raise ValueError('Concordancia inconsistente com as duas flags de pico')
    if df.pacotes_porta.lt(0).any():raise ValueError('Contagens negativas')
    if len(df.merge(top[CHAVE],on=CHAVE,how='inner'))!=len(top):
        raise ValueError('O arquivo top 50 nao esta integralmente contido nos picos')
    top['serie']=top.protocolo+'/'+top.porta.astype(str)
    por_porta=(df.groupby(['protocolo','porta','serie'],as_index=False)
      .agg(picos_uniao=('serie','size'),sinalizacoes_iforest=('pico_iforest','sum'),
        sinalizacoes_estatisticas=('pico_estatistico','sum'),concordancias=('concordancia','sum'),
        regioes_com_sinal=('regiao','nunique'),dias_distintos_com_sinal=('dia_utc','nunique'),
        pacotes_nos_picos=('pacotes_porta','sum')))
    por_porta['top50_maiores_scores']=por_porta.serie.map(top.serie.value_counts()).fillna(0).astype(int)
    por_porta['pct_do_total_picos_iforest']=100*por_porta.sinalizacoes_iforest/max(1,int(df.pico_iforest.sum()))
    por_porta=por_porta.sort_values('sinalizacoes_iforest',ascending=False).reset_index(drop=True)
    ml=df[df.pico_iforest].copy()
    sincronismo=(ml.groupby(['dia_utc','protocolo','porta','serie'],as_index=False)
        .agg(regioes_com_sinal=('regiao','nunique'),pacotes_porta_dias_sinalizados=('pacotes_porta','sum'),
             score_max=('score_anomalia','max'),score_mediano=('score_anomalia','median')))
    sincronismo['alcance_geografico_observado_pct']=100*sincronismo.regioes_com_sinal/26
    sincronismo=sincronismo.sort_values(['regioes_com_sinal','pacotes_porta_dias_sinalizados'],ascending=False).reset_index(drop=True)
    sequencias=achar_sequencias(ml)
    cruzado=df.merge(sensor[['regiao','dia_utc','mudanca_sensores_absoluta','sensores_distintos']],
                     on=['regiao','dia_utc'],how='left',validate='many_to_one',suffixes=('','_auditoria'))
    cruzado['sinal_de_variacao_sensores_5_ou_mais']=cruzado.mudanca_sensores_absoluta.notna()
    picos_sensores=cruzado[cruzado.sinal_de_variacao_sensores_5_ou_mais].copy()
    por_regiao=(ml.groupby('regiao',as_index=False).agg(
        sinalizacoes_iforest=('serie','size'),portas_distintas=('serie','nunique'),
        datas_com_sinal=('dia_utc','nunique'))
        .sort_values('sinalizacoes_iforest',ascending=False))
    por_mes=(ml.assign(mes=ml.dia_utc.dt.to_period('M').astype(str))
        .groupby(['mes','serie'],as_index=False).agg(sinalizacoes_iforest=('serie','size')))
    icmp['icmp_pct_conferido']=np.where(icmp.pacotes>0,100*icmp.icmp/icmp.pacotes,np.nan)
    icmp['diferenca_pct_registrado_calculado']=(icmp.icmp_pct_conferido-icmp.icmp_percentual).abs()
    if icmp.diferenca_pct_registrado_calculado.max()>1e-5:
        raise ValueError('Inconsistencia do percentual ICMP na auditoria')
    resumo_icmp=icmp.groupby('regiao',as_index=False).agg(
        dias_no_recorte=('dia_utc','size'),
        participacao_icmp_mediana_pct=('icmp_percentual','median'),
        participacao_icmp_min_pct=('icmp_percentual','min'),
        participacao_icmp_max_pct=('icmp_percentual','max'),
        sensores_min=('sensores_distintos','min'),sensores_max=('sensores_distintos','max'),
        pacotes_totais_dias_recortados=('pacotes','sum'),pacotes_icmp_dias_recortados=('icmp','sum'))
    resumo_icmp['participacao_icmp_ponderada_pct']=100*resumo_icmp.pacotes_icmp_dias_recortados/resumo_icmp.pacotes_totais_dias_recortados
    return {
       '01_sinalizacoes_por_porta.csv':por_porta,
       '02_dias_multirregionais_por_porta.csv':sincronismo,
       '03_sequencias_por_regiao_e_porta.csv':sequencias,
       '04_picos_cruzados_com_saltos_sensores.csv':picos_sensores,
       '05_resumo_casos_icmp.csv':resumo_icmp,
       '06_sinalizacoes_por_regiao.csv':por_regiao,
       '07_sinalizacoes_por_mes_e_porta.csv':por_mes,
       '08_picos_com_indicador_de_sensores.csv':cruzado,
    }

def gerar_roteiro(arquivos:dict,tabs:dict)->pd.DataFrame:
    linhas=[]
    sincr=tabs['02_dias_multirregionais_por_porta.csv']
    for _,x in sincr[sincr.regioes_com_sinal>=10].sort_values('regioes_com_sinal',ascending=False).head(15).iterrows():
        linhas.append({'prioridade':'Alta','tipo':'Sincronismo multirregional',
            'regiao_destino':'Multiplas regioes','inicio_utc':x.dia_utc,'fim_utc':x.dia_utc,
            'protocolo':x.protocolo,'porta':int(x.porta),'medida':f'{int(x.regioes_com_sinal)}/26 regioes',
            'pergunta':'Ha IPs/blocos de origem coincidentes entre sensores? Existe artefato comum de coleta?'})
    seq=tabs['03_sequencias_por_regiao_e_porta.csv']
    for _,x in seq[seq.dias_consecutivos_sinalizados>=5].head(20).iterrows():
        linhas.append({'prioridade':'Alta','tipo':'Sequencia prolongada',
            'regiao_destino':x.regiao,'inicio_utc':x.inicio,'fim_utc':x.fim,
            'protocolo':x.protocolo,'porta':int(x.porta),
            'medida':f'{int(x.dias_consecutivos_sinalizados)} dias',
            'pergunta':'A origem e constante? O volume e uniforme? Existem muitos enderecos do mesmo /24?'})
    icmp=arquivos['casos_para_investigar.csv']
    for r in ['me-south-1','ap-southeast-3']:
        x=icmp[(icmp.regiao==r)&(icmp.icmp_percentual>85)]
        if not x.empty:
            linhas.append({'prioridade':'Alta','tipo':'ICMP dominante no trafego regional',
                'regiao_destino':r,'inicio_utc':x.dia_utc.min(),'fim_utc':x.dia_utc.max(),
                'protocolo':'ICMP','porta':np.nan,'medida':f'{x.icmp_percentual.median():.1f}% mediana dias selecionados',
                'pergunta':'Quais tipos/codigos ICMP? Quantos sensores-hora estavam efetivamente ativos?'})
    sr=arquivos['saltos_quantidade_sensores.csv'].copy()
    sr['absdelta']=sr.mudanca_sensores_absoluta.abs()
    for _,x in sr.nlargest(8,'absdelta').iterrows():
        linhas.append({'prioridade':'Verificar cobertura','tipo':'Mudanca brusca de sensores identificados',
            'regiao_destino':x.regiao,'inicio_utc':x.dia_utc,'fim_utc':x.dia_utc,
            'protocolo':'','porta':np.nan,'medida':f'{int(x.mudanca_sensores_absoluta):+d} sensores vs dia anterior',
            'pergunta':'Os enderecos de sensor estao corretos? Houve sobreposicao de capturas/NAT?'})
    out=pd.DataFrame(linhas)
    return out.drop_duplicates(['tipo','regiao_destino','inicio_utc','protocolo','porta']).reset_index(drop=True)

def graficos(arquivos:dict,tabs:dict,saida:Path):
    p=tabs['01_sinalizacoes_por_porta.csv'].sort_values('sinalizacoes_iforest')
    fig,ax=plt.subplots(figsize=(10,5.4))
    bars=ax.barh(p.serie,p.sinalizacoes_iforest)
    ax.bar_label(bars,padding=3)
    ax.set(xlabel='Observacoes sinalizadas como pico pelo Isolation Forest',
           title='Experimento 2 | Frequencia de sinalizacao por porta (nao e volume de pacotes)')
    ax.grid(axis='x',alpha=.15);fig.tight_layout();fig.savefig(saida/'grafico_01_portas_sinalizadas.png',dpi=165);plt.close(fig)

    diario=tabs['02_dias_multirregionais_por_porta.csv']
    sub=diario[(diario.protocolo=='TCP')&(diario.porta==61616)].sort_values('dia_utc')
    if not sub.empty:
        dias=pd.date_range(sub.dia_utc.min(),sub.dia_utc.max(),freq='D')
        serie=sub.set_index('dia_utc').regioes_com_sinal.reindex(dias,fill_value=0)
        fig,ax=plt.subplots(figsize=(12,4.7))
        ax.plot(serie.index,serie.values,marker='o',markersize=3.2,linewidth=1.6)
        ax.set(title='TCP/61616 | Regioes AWS com pico sinalizado no mesmo dia',
               ylabel='Numero de regioes com sinalizacao',xlabel='Dia UTC',ylim=(0,27))
        ax.xaxis.set_major_formatter(mdates.DateFormatter('%d/%m/%Y'))
        ax.grid(alpha=.2);fig.autofmt_xdate();fig.tight_layout();fig.savefig(saida/'grafico_02_tcp61616_regioes_dia.png',dpi=165);plt.close(fig)

        ml=arquivos['picos_portas.csv']
        ml=ml[(ml.protocolo=='TCP')&(ml.porta==61616)&(ml.pico_iforest)]
        regioes=sorted(ml.regiao.unique());datas=sorted(ml.dia_utc.unique())
        ridx={v:i for i,v in enumerate(regioes)};didx={v:i for i,v in enumerate(datas)}
        matriz=np.zeros((len(regioes),len(datas)),dtype=float)
        for r,d in zip(ml.regiao,ml.dia_utc):matriz[ridx[r],didx[d]]=1
        fig,ax=plt.subplots(figsize=(13,8))
        ax.imshow(matriz,interpolation='nearest',aspect='auto',vmin=0,vmax=1,cmap='Blues')
        ax.set(yticks=range(len(regioes)),yticklabels=regioes,
               xticks=range(len(datas)),xticklabels=[pd.Timestamp(d).strftime('%d/%m') for d in datas],
               title='TCP/61616 | Presenca de sinalizacao por regiao nas datas com algum alerta',
               xlabel='Datas UTC (somente datas com sinalizacao)',ylabel='Regiao de destino AWS')
        plt.setp(ax.get_xticklabels(),rotation=65,ha='right');fig.tight_layout()
        fig.savefig(saida/'grafico_03_matriz_tcp61616.png',dpi=160);plt.close(fig)

    icmp=arquivos['casos_para_investigar.csv']
    fig,ax=plt.subplots(figsize=(11,4.4))
    for reg,x in icmp.groupby('regiao'):
        x=x.sort_values('dia_utc')
        ax.plot(x.dia_utc,x.icmp_percentual,marker='o',markersize=4,label=reg)
    ax.set(title='Casos ICMP | Participacao no trafego dos dias selecionados',
           ylabel='ICMP / total de pacotes (%)',xlabel='Dia UTC',ylim=(0,100))
    ax.legend();ax.grid(alpha=.15);ax.xaxis.set_major_formatter(mdates.DateFormatter('%d/%m'))
    fig.autofmt_xdate();fig.tight_layout();fig.savefig(saida/'grafico_04_icmp_participacao_casos.png',dpi=165);plt.close(fig)

    sensor=arquivos['saltos_quantidade_sensores.csv']
    top=sensor.regiao.value_counts().head(15).sort_values()
    fig,ax=plt.subplots(figsize=(9,5.5))
    bars=ax.barh(top.index,top.values)
    ax.bar_label(bars,padding=2)
    ax.set(xlabel='Dias com variacao absoluta de 5 ou mais sensores identificados',
           title='Auditoria | Frequencia de saltos da contagem de sensores por regiao')
    ax.grid(axis='x',alpha=.15);fig.tight_layout();fig.savefig(saida/'grafico_05_saltos_sensores.png',dpi=165);plt.close(fig)

def relatorio(arquivos,tabs,roteiro,saida:Path):
    p=arquivos['picos_portas.csv'];t=arquivos['top_50_anomalias_portas.csv']
    jumps=tabs['04_picos_cruzados_com_saltos_sensores.csv']
    portas=tabs['01_sinalizacoes_por_porta.csv'];sincr=tabs['02_dias_multirregionais_por_porta.csv']
    tcp=sincr[(sincr.protocolo=='TCP')&(sincr.porta==61616)].sort_values('regioes_com_sinal',ascending=False)
    high=portas.iloc[0]
    n=int(p.pico_iforest.sum());ne=int(p.pico_estatistico.sum());both=int(p.concordancia.sum())
    ratio=100*both/n if n else 0
    md=f'''# Exploração dos resultados do Experimento 2 — Cloud Telescope

## Escopo e interpretação

Os CSVs de entrada **já são filtros** de picos/anomalias e janelas de auditoria. Uma linha de `picos_portas.csv` representa uma combinação *região AWS (sensor de destino) + dia UTC + protocolo + porta*. Portanto, as contagens deste relatório referem-se **a sinalizações, não à população total de tráfego nem a ataques confirmados**.

Não houve novo treinamento nem consulta à NVD neste relatório. Fevereiro continua reservado como teste; não ajustar parâmetros do modelo com base na inspeção retrospectiva desse período.

## Conferência dos quatro arquivos

- Entradas: {len(p):,} observações na união dos dois detectores; {n:,} picos positivos pelo Isolation Forest; {ne:,} pelo detector estatístico; {both:,} por ambos ({ratio:.1f}% das sinalizações do Isolation Forest).
- Top 50: {len(t)} linhas, todas encontradas dentro do conjunto de picos; {int(t.pico_iforest.sum())} sinalizadas pelo Isolation Forest.
- Picos cruzados com uma mudança de **pelo menos 5** sensores identificados no mesmo dia/região: **{len(jumps)} linhas**, em **{jumps[['regiao','dia_utc']].drop_duplicates().shape[0]} combinações região-dia**. Atenção: esse indicador não mede *horas ativas* de sensor.
- A auditoria de ICMP contém {len(arquivos['casos_para_investigar.csv'])} linhas de dias/regiões escolhidos, não uma série completa.

## Por que não basta selecionar os 50 maiores scores?

- A maior frequência de picos foi de **{high.serie}: {int(high.sinalizacoes_iforest)} sinalizações**, em {int(high.regioes_com_sinal)} regiões AWS e {int(high.dias_distintos_com_sinal)} datas.
- Dentro do arquivo Top 50, **{int((t.protocolo.eq('TCP') & t.porta.eq(61616)).sum())} casos** são dessa porta. Frequência de uma alteração e severidade do *score* são critérios distintos.
- Em {tcp.iloc[0].dia_utc.strftime('%d/%m/%Y')}, **{int(tcp.iloc[0].regioes_com_sinal)}/26 regiões** tiveram sinalização em TCP/61616. Isso merece estudo de origem compartilhada, cobertura e coordenação temporal, mas não prova ataque, exploração de CVE ou botnet.

## Como ler os arquivos gerados

1. `01_sinalizacoes_por_porta.csv`: permite identificar quais portas geram mais sinalizações. Seu denominador é a lista de picos, **não todos os dias observados**.
2. `02_dias_multirregionais_por_porta.csv`: quantas regiões sinalizam a mesma porta no mesmo dia. Não implica uma origem comum sem cruzar IPs/blocos.
3. `03_sequencias_por_regiao_e_porta.csv`: dias **consecutivos sinalizados** por mesma região e porta, sem supor tráfego zero fora desses dias.
4. `04_picos_cruzados_com_saltos_sensores.csv`: cruzamento de picos e grandes variações de sensores (risco de confusão).
5. `05_resumo_casos_icmp.csv`: participação ICMP nos **recortes selecionados**; para tipos/códigos ICMP, é preciso o PCAP seletivo.
6. `06_sinalizacoes_por_regiao.csv`, `07_sinalizacoes_por_mes_e_porta.csv`: distribuição dos picos detectados, **não taxas de anomalia sobre o total de oportunidades**.
7. `08_picos_com_indicador_de_sensores.csv`: versão completa da união com um marcador de variação forte de cobertura.
8. `09_roteiro_prioritario_investigacao.csv`: fila de perguntas para examinar episódios e validar hipóteses, não resultado de atribuição.

## Próximas verificações recomendadas

- Revisar a distribuição de alertas da TCP/61616 por **origem IP /24, SYN, sensor individual e hora UTC**; os dados de picos agregados não revelam a origem.
- Verificar UDP/54321 (várias observações em `ap-east-1` e `ap-southeast-3`) e UDP/49715 (`ap-northeast-1`), incluindo duração e padrão por origem.
- Examinar tipo/código ICMP no recorte de Bahrein e Indonésia, e medir horas efetivas de captura antes de inferir taxas de tráfego.
- A diferença anterior de 243 pacotes entre auditoria global e a base regional continua **não explicada**. Não descartá-la sem conferir os filtros da extração.
- Depois de validar tecnicamente os sinais, estabelecer um arquivo de eventos externos com `evento_id`, data de ocorrência/publicação, fonte, protocolo/porta documentados, confiabilidade e descrição. A associação temporal ±15 dias é exploratória, não causal.

## Limitações

O Isolation Forest foi ajustado usando somente o treino cronológico; não recebeu rótulos de ataque nem CVEs. O score não é probabilidade de ataque. Portas são de **destino**; a região AWS localiza o **sensor**, e não o emissor. Variações de sensores distintos não quantificam sua disponibilidade contínua. Oscilações compartilhadas podem resultar de campanhas, backscatter, mecanismos de medição ou outros fatores.
'''
    (saida/'RELATORIO_EXPLORACAO.md').write_text(md,encoding='utf-8')
    dados={
      'picos_uniao':len(p),'picos_iforest':n,'picos_estatisticos':ne,'concordancias':both,
      'percentual_concordancia_sobre_iforest':round(ratio,4),
      'picos_cruzados_com_salto_sensores':len(jumps),
      'dias_regiao_com_salto_e_pico':int(jumps[['regiao','dia_utc']].drop_duplicates().shape[0]),
      'top50':len(t),'top50_tcp61616':int(((t.protocolo=='TCP')&(t.porta==61616)).sum()),
      'principal_porta_por_sinalizacoes':str(high.serie),
      'principal_porta_sinalizacoes':int(high.sinalizacoes_iforest),
      'principal_porta_regioes':int(high.regioes_com_sinal),
      'principal_porta_dias_distintos':int(high.dias_distintos_com_sinal),
      'roteiro_casos':len(roteiro),
      'ressalvas':['O arquivo de picos ja e filtrado: nao inferir prevalencia de anomalias no dataset todo.',
       'Os scores nao indicam probabilidade de ataque.',
       'Regiao AWS e do sensor, nao IP de origem.',
       'Concordancia entre metodos nao demonstra acuracia.',
       'A inspecao de fevereiro nao deve guiar ajuste de hiperparametros.']
    }
    (saida/'RESUMO_EXPLORACAO.json').write_text(json.dumps(dados,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(dados,ensure_ascii=False,indent=2))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--entrada',type=Path,default=Path('entradas'),help='Pasta com os 4 CSVs do Experimento 2')
    p.add_argument('--saida',type=Path,default=Path('saidas'),help='Pasta de graficos/tabelas/relatorio')
    args=p.parse_args();args.saida.mkdir(parents=True,exist_ok=True)
    arquivos=carregar(args.entrada)
    tabs=tabelas(arquivos)
    for nome,df in tabs.items():guardar_csv(df,args.saida,nome)
    roteiro=gerar_roteiro(arquivos,tabs)
    guardar_csv(roteiro,args.saida,'09_roteiro_prioritario_investigacao.csv')
    graficos(arquivos,tabs,args.saida)
    relatorio(arquivos,tabs,roteiro,args.saida)
    print(f'Arquivos gerados em: {args.saida.resolve()}')

if __name__=='__main__':main()
