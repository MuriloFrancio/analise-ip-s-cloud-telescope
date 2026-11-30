#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Caracteriza a populacao completa B2 (2-9), M (10-999), A (>=1000).

Lê exclusivamente o SQLite criado por extrair_comportamento_populacao.py.
Não seleciona amostra, não aplica clustering e não altera o banco original.

Fontes:
    origens_resumo: 1 linha por IP, comportamento agregado em todo o periodo.
    ip_dias: IP + dia UTC observado (para mes real, nao inferido por inicio/fim).
    ip_portas: IP + protocolo TCP/UDP + porta de DESTINO (distinta por IP).

IMPORTANTE: ip_portas nao indica em qual dia cada porta foi usada.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import ipaddress
import json
from pathlib import Path
import sqlite3

CLASSES = ('B2', 'M', 'A')
PROTOCOLS = {6: 'TCP', 17: 'UDP'}


def classe(pacotes: int) -> str | None:
    if pacotes <= 1:
        return None
    if pacotes <= 9:
        return 'B2'
    if pacotes <= 999:
        return 'M'
    return 'A'


def faixa(valor: int, cortes: tuple[int, ...], etiquetas: tuple[str, ...]) -> str:
    for maximo, nome in zip(cortes, etiquetas):
        if valor <= maximo:
            return nome
    return etiquetas[-1]


def faixa_dias(valor: int) -> str:
    return faixa(valor, (1, 9, 29, 89), ('1', '2-9', '10-29', '30-89', '90+'))


def faixa_portas(valor: int) -> str:
    return faixa(valor, (0, 1, 4, 19, 99), ('0 (sem TCP/UDP)', '1', '2-4', '5-19', '20-99', '100+'))


def faixa_intervalo(valor: int, dias: int) -> str:
    if dias < 2:
        return 'nao se aplica (1 dia)'
    return faixa(valor, (0, 6, 29, 59), ('0', '1-6', '7-29', '30-59', '60+'))


def ipv4_prefixo24(ip: str) -> str:
    try:
        end = ipaddress.ip_address(ip)
        if end.version != 4:
            return ''
        return str(ipaddress.IPv4Address(int(end) & 0xFFFFFF00)) + '/24'
    except ValueError:
        return ''


def gravar_csv(destino: Path, cabecalho, linhas):
    with destino.open('w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(cabecalho)
        w.writerows(linhas)


def mediana_hist(contagem: Counter) -> float | None:
    """Mediana exata, sem guardar uma lista com milhoes de valores."""
    n = sum(contagem.values())
    if not n:
        return None
    pos1 = (n - 1) // 2
    pos2 = n // 2
    acumulado = 0
    v1 = v2 = None
    for x, freq in sorted(contagem.items()):
        proximo = acumulado + freq
        if v1 is None and proximo > pos1:
            v1 = x
        if proximo > pos2:
            v2 = x
            break
        acumulado = proximo
    return (v1 + v2) / 2


def conectar_leitura(banco: Path) -> sqlite3.Connection:
    if not banco.is_file():
        raise FileNotFoundError(f'Banco inexistente: {banco}')
    con = sqlite3.connect(banco.resolve().as_uri() + '?mode=ro', uri=True, timeout=120)
    faltam = {'origens_resumo', 'ip_dias', 'ip_portas', 'arquivos'} - {
        row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    if faltam:
        con.close()
        raise ValueError(f'Banco sem as tabelas esperadas: {sorted(faltam)}')
    return con


def conferir(con, permitir_parcial: bool, esperado_pcaps: int) -> dict:
    ok, erros = con.execute('''SELECT SUM(CASE WHEN status='ok' THEN 1 ELSE 0 END),
          SUM(CASE WHEN status='erro' THEN 1 ELSE 0 END) FROM arquivos''').fetchone()
    ok, erros = int(ok or 0), int(erros or 0)
    qtd_origens, pacotes = con.execute(
        'SELECT COUNT(*), COALESCE(SUM(pacotes),0) FROM origens_resumo'
    ).fetchone()
    q_dias = con.execute('SELECT COUNT(*) FROM ip_dias').fetchone()[0]
    q_portas = con.execute('SELECT COUNT(*) FROM ip_portas').fetchone()[0]
    if erros and not permitir_parcial:
        raise ValueError(f'Foram encontrados {erros} PCAPs com erro. Corrija-os ou passe --permitir-parcial.')
    if not ok:
        raise ValueError('Banco sem PCAPs concluídos.')
    if esperado_pcaps and ok != esperado_pcaps and not permitir_parcial:
        raise ValueError(f'Banco tem {ok} PCAPs OK; esperado {esperado_pcaps}. Corrija ou use --permitir-parcial.')
    info = {'pcaps_ok': ok, 'pcaps_erro': erros, 'ips_populacao': qtd_origens,
            'pacotes_origens': pacotes, 'combinacoes_ip_dia': q_dias,
            'combinacoes_ip_porta_tcp_udp': q_portas,
            'analise_sem_amostragem': True}
    return info


def executar(args):
    saida = args.saida
    saida.mkdir(parents=True, exist_ok=True)
    con = conectar_leitura(args.banco)
    try:
        conferencia = conferir(con, args.permitir_parcial, args.esperado_pcaps)
        print('Conferência do banco:', json.dumps(conferencia, ensure_ascii=False), flush=True)

        # Os resumos de classe usam SOMENTE dados de toda a população.
        estat = {c: Counter() for c in CLASSES}
        med_dias = {c: Counter() for c in CLASSES}
        med_portas = {c: Counter() for c in CLASSES}  # apenas IPs com TCP/UDP
        dist_dias, dist_portas, dist_gap = Counter(), Counter(), Counter()
        dist_protocolos = Counter()
        blocos = defaultdict(lambda: [0, 0, 0, 0, 0, 0, 0])
        # campos: ips, pacotes, ips_em_2dias, ips_com_gap30, tcp, udp, icmp
        classes_por_bloco = Counter()
        total = 0
        ipv4 = 0
        registros_ips = saida / 'atributos_ips_b2_m_a.csv'
        handle = None
        try:
            if not args.sem_atributos:
                handle = registros_ips.open('w', newline='', encoding='utf-8-sig')
                cw = csv.writer(handle)
                cw.writerow(['ip', 'classe', 'bloco_24', 'pacotes', 'tcp', 'udp', 'icmp', 'outros',
                             'pct_tcp', 'pct_udp', 'pct_icmp', 'syn', 'synack', 'rst',
                             'dias_observados', 'maior_intervalo_sem_observacao_dias',
                             'primeiro_dia_utc', 'ultimo_dia_utc', 'intervalo_calendario_dias',
                             'pacotes_por_dia_observado', 'portas_tcp_distintas',
                             'portas_udp_distintas', 'portas_tcp_udp_distintas',
                             'quantidade_protocolos'])
            sql = '''SELECT ip,pacotes,tcp,udp,icmp,outros,syn,synack,rst,
                            primeira_observacao,ultima_observacao,
                            dias_observados,maior_intervalo_sem_observacao_dias,
                            portas_tcp_udp_distintas,portas_tcp_distintas,portas_udp_distintas
                       FROM origens_resumo WHERE pacotes > 1 ORDER BY ip'''
            for r in con.execute(sql):
                (ip,n,tcp,udp,icmp,outros,syn,synack,rst,ts0,ts1,
                 dias,gap,portas,ptcp,pudp) = r
                c = classe(n)
                if c is None:
                    continue
                total += 1
                if dias < 1 or n < dias or (tcp + udp + icmp + outros != n):
                    raise ValueError(f'Registro inconsistente para {ip}: pacotes/dias/protocolos')
                nproto = sum(x > 0 for x in (tcp,udp,icmp,outros))
                data0 = datetime.fromtimestamp(ts0, timezone.utc).date()
                data1 = datetime.fromtimestamp(ts1, timezone.utc).date()
                span = (data1 - data0).days + 1
                ppdia = n / dias
                s = estat[c]
                s['ips'] += 1
                s['pacotes'] += n
                s['soma_dias'] += dias
                s['soma_portas_por_ip'] += portas
                s['ips_2mais_dias'] += dias >= 2
                s['ips_30mais_dias'] += dias >= 30
                s['ips_2mais_protocolos'] += nproto >= 2
                s['ips_gap30'] += dias >= 2 and gap >= 30
                s['ips_tcp_udp'] += tcp > 0 or udp > 0
                s['tcp'] += tcp
                s['udp'] += udp
                s['icmp'] += icmp
                s['outros'] += outros
                med_dias[c][dias] += 1
                if tcp > 0 or udp > 0:
                    med_portas[c][portas] += 1
                dist_dias[(c,faixa_dias(dias))] += 1
                dist_portas[(c,faixa_portas(portas))] += 1
                dist_gap[(c,faixa_intervalo(gap,dias))] += 1
                dist_protocolos[(c,nproto)] += 1
                bloco = ipv4_prefixo24(ip)
                if bloco:
                    ipv4 += 1
                    b = blocos[(c, bloco)]
                    b[0] += 1
                    b[1] += n
                    b[2] += dias >= 2
                    b[3] += dias >= 2 and gap >= 30
                    b[4] += tcp > 0
                    b[5] += udp > 0
                    b[6] += icmp > 0
                    classes_por_bloco[bloco] += 1
                if handle:
                    cw.writerow([ip,c,bloco,n,tcp,udp,icmp,outros,
                                 round(100*tcp/n,4),round(100*udp/n,4),round(100*icmp/n,4),
                                 syn,synack,rst,dias,gap,str(data0),str(data1),span,
                                 round(ppdia,4),ptcp,pudp,portas,nproto])
                if total % 250000 == 0:
                    print(f'  IPs caracterizados: {total:,}', flush=True)
        finally:
            if handle:
                handle.close()

        resumo = []
        for c in CLASSES:
            s = estat[c]
            n = s['ips']
            resumo.append([c,n,s['pacotes'],round(100*n/total,4) if total else 0,
                           round(s['pacotes']/n,4) if n else 0,
                           mediana_hist(med_dias[c]),mediana_hist(med_portas[c]),
                           round(100*s['ips_2mais_dias']/n,3) if n else 0,
                           round(100*s['ips_30mais_dias']/n,3) if n else 0,
                           round(100*s['ips_2mais_protocolos']/n,3) if n else 0,
                           round(100*s['ips_gap30']/s['ips_2mais_dias'],3)
                           if s['ips_2mais_dias'] else 0,
                           s['ips_tcp_udp'],s['tcp'],s['udp'],s['icmp'],s['outros']])
        gravar_csv(saida/'01_resumo_por_classe.csv',
                   ['classe','ips','pacotes','pct_ips_b2_m_a','media_pacotes_por_ip',
                    'mediana_dias','mediana_portas_entre_usuarios_tcp_udp',
                    'pct_ips_2mais_dias','pct_ips_30mais_dias','pct_ips_2mais_protocolos',
                    'pct_gap30_entre_2mais_dias','ips_com_tcp_udp',
                    'pacotes_tcp','pacotes_udp','pacotes_icmp','pacotes_outros'],resumo)

        def salvar_dist(nome, contagem, eixo, labels):
            gravar_csv(saida/nome,['classe',eixo,'ips','pct_da_classe'],
                       ((c,label,contagem[(c,label)],
                         round(100*contagem[(c,label)]/estat[c]['ips'],4)
                         if estat[c]['ips'] else 0)
                        for c in CLASSES for label in labels))
        salvar_dist('02_distribuicao_dias.csv',dist_dias,'dias_faixa',
                    ('1','2-9','10-29','30-89','90+'))
        salvar_dist('03_distribuicao_portas.csv',dist_portas,'portas_faixa',
                    ('0 (sem TCP/UDP)','1','2-4','5-19','20-99','100+'))
        salvar_dist('04_intervalos_sem_observacao.csv',dist_gap,'intervalo_dias_faixa',
                    ('nao se aplica (1 dia)','0','1-6','7-29','30-59','60+'))
        salvar_dist('05_numero_protocolos.csv',dist_protocolos,'numero_protocolos',
                    (0,1,2,3,4))

        # Todos os blocos /24, inclusive pequenos e raros (nao aplicar filtro nos dados).
        gravar_csv(saida/'06_blocos_24_por_classe.csv',
                   ['classe','bloco_24','ips_distintos','pacotes','ips_observados_em_2mais_dias',
                    'ips_com_intervalo_30mais','ips_com_tcp','ips_com_udp','ips_com_icmp'],
                   ((c,bl,*v) for (c,bl),v in sorted(blocos.items())))
        # Composição conjunta: identifica prefixos com origens em duas ou tres classes.
        composicao = defaultdict(lambda: [0,0,0])
        for (cc, bl), v in blocos.items():
            composicao[bl][CLASSES.index(cc)] = v[0]
        gravar_csv(saida/'06b_blocos_24_composicao_entre_classes.csv',
                   ['bloco_24','ips_b2','ips_m','ips_a','ips_total','numero_classes_presentes'],
                   ((bl, vals[0], vals[1], vals[2], sum(vals), sum(n>0 for n in vals))
                    for bl,vals in sorted(composicao.items())))
        # Os top-n blocos servem apenas para exploracao/visualizacao.
        blocos_top = []
        top_keys = set()
        for c in CLASSES:
            ordenados = sorted(((bl,v) for (cc,bl),v in blocos.items() if cc==c),
                               key=lambda x:(-x[1][0],x[0]))[:args.top_blocos]
            for bl,v in ordenados:
                top_keys.add((c,bl))
                blocos_top.append([c,bl,*v])
        gravar_csv(saida/'07_blocos_destaque.csv',
                   ['classe','bloco_24','ips_distintos','pacotes','ips_observados_em_2mais_dias',
                    'ips_com_intervalo_30mais','ips_com_tcp','ips_com_udp','ips_com_icmp'],blocos_top)

        # Percorrer o indice IP/dia preservando observacoes exatas de cada mes.
        # Um IP e contado no maximo uma vez EM CADA MES, mesmo quando aparece em 20 dias.
        mensal = Counter()
        dias_mensais = Counter()
        dias_blocos_top = defaultdict(set)
        meses_por_bloco = defaultdict(int)  # mascara compacta: meses distintos por classe e /24
        if not args.sem_historico:
            print('  Analisando calendario de observacoes por IP...', flush=True)
            cursor_ips = iter(con.execute('SELECT ip,pacotes FROM origens_resumo ORDER BY ip'))
            atual = next(cursor_ips, None)
            last_ip_mes = None
            cache_mes = {}
            indices_meses = {}
            ultimo_ip_prefixo = None
            prefixo_em_cache = ''
            for ip,dia in con.execute('SELECT ip,dia_epoch FROM ip_dias ORDER BY ip,dia_epoch'):
                while atual is not None and atual[0] < ip:
                    atual = next(cursor_ips, None)
                if atual is None or atual[0] != ip:
                    raise ValueError(f'ip_dias sem correspondente em origens_resumo: {ip}')
                c = classe(atual[1])
                if c is None:
                    continue
                m = cache_mes.get(dia)
                if m is None:
                    m = datetime.fromtimestamp(dia*86400,timezone.utc).strftime('%Y-%m')
                    cache_mes[dia] = m
                if (ip,m) != last_ip_mes:
                    mensal[(c,m)] += 1
                    last_ip_mes = (ip,m)
                dias_mensais[(c,m)] += 1  # IP-dia, nao pacotes
                if ip != ultimo_ip_prefixo:
                    prefixo_em_cache = ipv4_prefixo24(ip)
                    ultimo_ip_prefixo = ip
                bloco = prefixo_em_cache
                if bloco:
                    if m not in indices_meses:
                        indices_meses[m] = len(indices_meses)
                    meses_por_bloco[(c,bloco)] |= (1 << indices_meses[m])
                if (c,bloco) in top_keys:
                    dias_blocos_top[(c,bloco)].add(dia)
            gravar_csv(saida/'08_atividade_mensal.csv',
                       ['classe','mes_utc','ips_distintos_ativos_no_mes','ip_dias_no_mes',
                        'pct_dos_ips_da_classe_observados_no_mes'],
                       ((c,m,mensal[c,m],dias_mensais[c,m],
                         round(100*mensal[c,m]/estat[c]['ips'],4))
                        for c,m in sorted(mensal)))
            gravar_csv(saida/'12_blocos_24_meses.csv',
                       ['classe','bloco_24','meses_distintos_com_observacao'],
                       ((c,bl,mascara.bit_count())
                        for (c,bl),mascara in sorted(meses_por_bloco.items())))
            gravar_csv(saida/'09_blocos_destaque_dias.csv',
                       ['classe','bloco_24','ips_distintos','dias_distintos_do_bloco'],
                       ((c,b,blocos[c,b][0],len(dias_blocos_top[c,b]))
                        for c,b in sorted(top_keys)))

        # Portas distintas por IP: uma origem conta uma vez em cada porta usada.
        # NAO equivale ao volume de pacotes para aquela porta.
        portas = Counter()
        portas_top_blocos = Counter()
        if not args.sem_portas:
            print('  Analisando portas TCP/UDP distintas por IP...', flush=True)
            cur_ips = iter(con.execute('SELECT ip,pacotes FROM origens_resumo ORDER BY ip'))
            atual = next(cur_ips, None)
            ultimo_ip_prefixo = None
            prefixo_em_cache = ''
            for ip, proto, porta in con.execute('SELECT ip,protocolo,porta FROM ip_portas ORDER BY ip,protocolo,porta'):
                while atual is not None and atual[0] < ip:
                    atual = next(cur_ips, None)
                if atual is None or atual[0] != ip:
                    raise ValueError(f'ip_portas sem correspondente em origens_resumo: {ip}')
                c = classe(atual[1])
                if c is None:
                    continue
                portas[(c,PROTOCOLS.get(proto,str(proto)),porta)] += 1
                if ip != ultimo_ip_prefixo:
                    prefixo_em_cache = ipv4_prefixo24(ip)
                    ultimo_ip_prefixo = ip
                bl = prefixo_em_cache
                if (c,bl) in top_keys:
                    portas_top_blocos[(c,bl,PROTOCOLS.get(proto,str(proto)),porta)] += 1
            gravar_csv(saida/'10_portas_por_classe.csv',
                       ['classe','protocolo','porta_destino','ips_distintos_que_usaram_a_porta'],
                       ((c,p,porta,n) for (c,p,porta),n in sorted(portas.items())))
            gravar_csv(saida/'11_portas_blocos_destaque.csv',
                       ['classe','bloco_24','protocolo','porta_destino','ips_distintos_que_usaram_a_porta'],
                       ((c,b,p,porta,n) for (c,b,p,porta),n in sorted(portas_top_blocos.items())))

        criar_graficos(saida, estat, resumo, dist_dias, dist_portas, mensal,
                       portas, blocos_top, args.top_portas)
        relatorio = {
            **conferencia,
            'ips_caracterizados_b2_m_a': total,
            'ips_ipv4_com_bloco': ipv4,
            'blocos_24_distintos_nas_tres_classes': len(classes_por_bloco),
            'blocos_classe_combinacoes': len(blocos),
            'classe_contagens': {c:dict(estat[c]) for c in CLASSES},
            'opcoes': {'sem_atributos':args.sem_atributos,'sem_historico':args.sem_historico,
                       'sem_portas':args.sem_portas,'top_blocos':args.top_blocos},
            'limitacoes': [
                'Classes sao limites operacionais de VOLUME no periodo, nao rotulos de ataque.',
                'Um IP pode aparecer em mais de um mes; os meses nao sao grupos exclusivos.',
                'Quantidade de portas distintas e contagem de IPs por porta nao sao pacotes por porta.',
                'Data de uso de cada porta e regiao AWS de destino NAO estao no populacao.sqlite.',
                'Ausencia de observacao nao prova inatividade; cobertura de sensores varia.',
                'Prefixos /24 sao agrupamentos numericos, nao prefixos BGP anunciados.',
                'Março de 2024 possui cobertura parcial; totais mensais crus nao devem ser comparados como meses completos.',
                'Caracteristicas temporais e diversidade de portas sao limitadas pelo volume de pacotes.'
            ]
        }
        (saida/'resumo_caracterizacao.json').write_text(
            json.dumps(relatorio,ensure_ascii=False,indent=2),encoding='utf-8')
        print('Concluido:', total,'IPs nas classes B2/M/A. Resultados em',saida,flush=True)
    finally:
        con.close()


def criar_graficos(saida, estat, resumo, dist_dias, dist_portas, mensal, portas, blocos_top, top_portas):
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        import numpy as np
    except ImportError:
        print('AVISO: instale matplotlib e numpy para gerar os graficos. CSVs continuam disponiveis.')
        return
    # Populacao e pacotes em painéis diferentes, evita escalas enganosas.
    fig,axs=plt.subplots(1,2,figsize=(11,4.5))
    labels=list(CLASSES)
    axs[0].bar(labels,[estat[c]['ips'] for c in labels])
    axs[0].set(title='Quantidade de IPs',ylabel='IPs distintos')
    axs[1].bar(labels,[estat[c]['pacotes'] for c in labels])
    axs[1].set(title='Volume de pacotes',ylabel='Pacotes no periodo')
    for ax in axs: ax.grid(axis='y',alpha=.2)
    fig.suptitle('B2, M e A — populacao completa')
    fig.tight_layout(); fig.savefig(saida/'01_ips_e_pacotes_por_classe.png',dpi=155);plt.close(fig)

    for nome, dist, categorias, titulo in (
        ('02_dias_por_classe.png',dist_dias,('1','2-9','10-29','30-89','90+'),'Distribuicao de dias observados'),
        ('03_portas_por_classe.png',dist_portas,('0 (sem TCP/UDP)','1','2-4','5-19','20-99','100+'),'Diversidade de portas TCP/UDP por IP')
    ):
        x=np.arange(len(categorias)); width=.25
        fig,ax=plt.subplots(figsize=(12,5))
        for i,c in enumerate(CLASSES):
            n=estat[c]['ips']
            yy=[100*dist[c,cat]/n if n else 0 for cat in categorias]
            ax.bar(x+(i-1)*width,yy,width,label=c)
        ax.set_xticks(x);ax.set_xticklabels(categorias)
        ax.set(ylabel='% dos IPs da propria classe',title=titulo)
        ax.grid(axis='y',alpha=.2);ax.legend()
        fig.tight_layout();fig.savefig(saida/nome,dpi=155);plt.close(fig)
    if mensal:
        meses=sorted({m for c,m in mensal});x=np.arange(len(meses))
        fig,ax=plt.subplots(figsize=(11,5))
        for c in CLASSES:
            n=estat[c]['ips']
            ax.plot(x,[100*mensal[c,m]/n if n else 0 for m in meses],marker='o',label=c)
        ax.set_xticks(x);ax.set_xticklabels(meses,rotation=25)
        ax.set(ylabel='% da classe observado no mes',title='Presenca mensal de IPs (meses nao exclusivos)')
        ax.grid(alpha=.2);ax.legend();fig.tight_layout()
        fig.savefig(saida/'04_presenca_mensal_por_classe.png',dpi=155);plt.close(fig)
    if portas:
        fig,axs=plt.subplots(1,3,figsize=(16,5))
        for ax,c in zip(axs,CLASSES):
            melhores=sorted(((p,po,n) for (cc,p,po),n in portas.items() if cc==c),
                            key=lambda x:(-x[2],x[0],x[1]))[:top_portas]
            best=melhores[::-1]
            ax.barh([f'{p}/{po}' for p,po,n in best],[n for p,po,n in best])
            ax.set(title=f'{c}: portas mais frequentes',xlabel='IPs distintos que usaram a porta')
            ax.grid(axis='x',alpha=.2)
        fig.suptitle('Portas de destino (uma origem pode contar em varias portas)')
        fig.tight_layout();fig.savefig(saida/'05_top_portas_por_classe.png',dpi=155);plt.close(fig)
    if blocos_top:
        fig,axs=plt.subplots(1,3,figsize=(15,6))
        for ax,c in zip(axs,CLASSES):
            pontos=[(linha[1],linha[2]) for linha in blocos_top if linha[0]==c][:12][::-1]
            ax.barh([a for a,b in pontos],[b for a,b in pontos])
            ax.set(title=f'{c}: blocos /24 com mais origens',xlabel='IPs distintos')
            ax.grid(axis='x',alpha=.2)
        fig.tight_layout();fig.savefig(saida/'06_top_blocos_24.png',dpi=155);plt.close(fig)


def main():
    p=argparse.ArgumentParser(description='Caracterizacao de B2, M e A sobre a populacao completa no SQLite.')
    p.add_argument('--banco',type=Path,required=True,help='Caminho para populacao.sqlite')
    p.add_argument('--saida',type=Path,default=Path('outputs/caracterizacao_b2_m_a'))
    p.add_argument('--esperado-pcaps',type=int,default=0,help='Confere total de PCAPs (use 21326 no Dataset 3)')
    p.add_argument('--top-blocos',type=int,default=20,help='Blocos por classe mostrados nos destaques')
    p.add_argument('--top-portas',type=int,default=15,help='Portas por classe mostradas nos graficos')
    p.add_argument('--sem-atributos',action='store_true',help='Nao exporta CSV por IP (economiza espaco)')
    p.add_argument('--sem-historico',action='store_true',help='Pula a leitura de IP/dia e a serie mensal')
    p.add_argument('--sem-portas',action='store_true',help='Pula tabela de portas frequentes (mantem diversidade individual)')
    p.add_argument('--permitir-parcial',action='store_true',help='Permite analisar banco com PCAPs em erro; resultados parciais')
    a=p.parse_args()
    if a.top_blocos < 1 or a.top_portas < 1 or a.esperado_pcaps < 0:
        p.error('--top-blocos e --top-portas devem ser maiores que zero')
    try:
        executar(a)
    except (sqlite3.Error,ValueError,FileNotFoundError) as exc:
        p.error(str(exc))

if __name__=='__main__':
    main()
