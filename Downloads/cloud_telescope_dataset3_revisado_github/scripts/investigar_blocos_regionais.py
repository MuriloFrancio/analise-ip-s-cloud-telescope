#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Analisa blocos /24 específicos por região AWS e dia, com IPs exatos.

Depende do regional.sqlite criado por extrair_metricas_regionais.py.
A tabela ip_regiao contém 1 linha por IP+região (distinto no período);
ip_regiao_dia contém 1 linha por IP+região+dia (distinto nesse dia).
Mesmo bloco pode ter IPs observados em várias regiões.
"""
import argparse
from collections import defaultdict, Counter
import csv
import ipaddress
from pathlib import Path
import sqlite3

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def csv_salvar(path,cab,linhas):
    with path.open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f);w.writerow(cab);w.writerows(linhas)


def main():
    p=argparse.ArgumentParser(description='Detalhar blocos IPv4 /24 por região AWS')
    p.add_argument('--banco',type=Path,required=True)
    p.add_argument('--saida',type=Path,default=Path('outputs/relatorio_regional/blocos_foco'))
    p.add_argument('--bloco',action='append',required=True,help='Ex.: 112.94.189.0/24 (repita para mais)')
    args=p.parse_args();args.saida.mkdir(parents=True,exist_ok=True)
    blocos=[]
    for nome in args.bloco:
        b=ipaddress.ip_network(nome,strict=True)
        if b.version!=4 or b.prefixlen!=24:p.error('Informe blocos IPv4 /24, sem hostbits')
        blocos.append(b)
    con=sqlite3.connect(args.banco,timeout=120)
    try:
        print('Criando índice para consulta de prefixo (somente na primeira execução)...',flush=True)
        con.execute('CREATE INDEX IF NOT EXISTS idx_prefixo_diario ON ip_regiao_dia(prefixo24,regiao,dia,classe)')
        con.execute('CREATE INDEX IF NOT EXISTS idx_prefixo_regiao ON ip_regiao(prefixo24,regiao,classe)')
        con.commit()
        for bloco in blocos:
            texto=str(bloco);binario=bloco.network_address.packed[:3]
            periodo=list(con.execute('''SELECT regiao,classe,COUNT(*) FROM ip_regiao
                WHERE prefixo24=? GROUP BY regiao,classe ORDER BY regiao,classe''',(binario,)))
            diario=list(con.execute('''SELECT regiao,dia,classe,COUNT(*) FROM ip_regiao_dia
                WHERE prefixo24=? GROUP BY regiao,dia,classe ORDER BY dia,regiao,classe''',(binario,)))
            prefixo=texto.replace('/','_')
            csv_salvar(args.saida/(prefixo+'_regioes.csv'),['regiao','classe','ips_distintos_periodo'],periodo)
            csv_salvar(args.saida/(prefixo+'_diario.csv'),['regiao','dia_utc','classe','ips_distintos_no_dia'],diario)
            por_regiao=Counter()
            for reg,cl,n in periodo:por_regiao[reg]+=n
            # IPs que alcançaram mais de uma região aparecem em mais de uma barra.
            fig,ax=plt.subplots(figsize=(10,7))
            x=sorted(por_regiao,key=por_regiao.get)
            ax.barh(x,[por_regiao[r] for r in x]);ax.set(xlabel='IPs distintos neste bloco/região',title=f'{texto} — regiões AWS de destino')
            fig.tight_layout();fig.savefig(args.saida/(prefixo+'_regioes.png'),dpi=150);plt.close(fig)
            dias=sorted({d for r,d,c,n in diario})
            classes=('B1','B2','M','A')
            valores=defaultdict(Counter)
            for reg,d,cl,n in diario:valores[cl][d]+=n
            if dias:
                fig,ax=plt.subplots(figsize=(12,4))
                for cl in classes:ax.plot(dias,[valores[cl][d] for d in dias],label=cl)
                ax.legend();ax.grid(alpha=.2);ax.set(xlabel='Dia UTC',ylabel='Presenças IP-região-dia',title=f'{texto} — observações diárias por classe')
                ax.tick_params(axis='x',rotation=65);fig.tight_layout()
                fig.savefig(args.saida/(prefixo+'_diario.png'),dpi=150);plt.close(fig)
            print(f'{texto}: {sum(por_regiao.values())} combinações IP-região, {len(por_regiao)} regiões, {len(dias)} dias',flush=True)
    finally:con.close()

if __name__=='__main__':main()
