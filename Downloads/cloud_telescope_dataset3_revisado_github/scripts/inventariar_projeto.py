#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Inventario NAO DESTRUTIVO do repositorio local: NUNCA move, apaga ou altera arquivos."""
from __future__ import annotations
import argparse,csv,json,os
from pathlib import Path
IGNORAR={'.git','.venv','venv','node_modules','__pycache__','.pytest_cache'}
def sugerir(rel:Path)->tuple[str,str]:
    n=rel.name.lower(); parts={x.lower() for x in rel.parts}
    if n.endswith(('.pcap','.pcap.gz')) or 'raw_dataset' in n or n.endswith('.sqlite'):
        return 'dados_brutos_ou_bancos','nao_publicar_automaticamente'
    if n.endswith(('.py','.ipynb')):
        if any(s in n for s in ('isolation','series_temporais','anomalias','eventos','correlacionar','metricas_regionais')):
            return 'scripts_pipeline_ia','revisar_e_preservar'
        if any(s in n for s in ('auditar','valida','caracteriz','cluster','b1','cve','piloto','ripestat')):
            return 'pesquisa_exploratoria','revisar_antes_de_arquivar'
        return 'outros_scripts','revisar_manual'
    if n.endswith(('.csv','.parquet','.json')):
        return 'outputs_e_amostras','avaliar_licenca_tamanho_e_reprodutibilidade'
    if n.endswith(('.png','.jpg','.jpeg','.svg','.pdf','.docx')):
        return 'documentacao_ou_graficos','revisar_para_relatorio'
    if n.endswith(('.zip','.7z','.rar')):
        return 'arquivos_compactados','revisar_duplicidade_sem_excluir'
    return 'outros','revisar_manual'
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--raiz',type=Path,required=True)
    p.add_argument('--saida',type=Path,required=True)
    a=p.parse_args()
    if not a.raiz.is_dir():p.error('Raiz não existe')
    linhas=[]
    for diretorio, subpastas, arquivos in os.walk(a.raiz):
        # Evita visitar .git/.venv/node_modules completamente.
        subpastas[:] = [sub for sub in subpastas if sub not in IGNORAR]
        for nome in arquivos:
            entry=Path(diretorio)/nome
            if entry.is_symlink() or not entry.is_file(): continue
            rel=entry.relative_to(a.raiz);grupo,acao=sugerir(rel)
            linhas.append({'arquivo_relativo':str(rel),'bytes':entry.stat().st_size,
                           'grupo_sugerido':grupo,'acao_sugerida':acao})
    a.saida.mkdir(parents=True,exist_ok=True)
    with (a.saida/'inventario_arquivos.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['arquivo_relativo','bytes','grupo_sugerido','acao_sugerida'])
        w.writeheader();w.writerows(sorted(linhas,key=lambda r:r['arquivo_relativo']))
    total=sum(x['bytes'] for x in linhas)
    print(json.dumps({'arquivos':len(linhas),'bytes_total_catalogado':total,
                      'recomendacao':'O script NAO moveu, copiou ou excluiu nada. Classificacoes sao heuristicas.'},
                      indent=2,ensure_ascii=False))
    print('Inventário:',a.saida/'inventario_arquivos.csv')
if __name__=='__main__':main()
