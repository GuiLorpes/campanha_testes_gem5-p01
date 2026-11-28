#!/usr/bin/env python3
"""
Campanha experimental do Projeto 1 (seção 10.10): roda TODAS as combinações do
experimento fatorial, extrai as métricas e gera os gráficos, com um único comando.

    python3 campanha_p01.py --gem5 gem5-p01/build/X86/gem5.opt \\
            --config sistema_p01.py --bin-dir bin --saida resultados --jobs 4

Fatores (tabela 10.4): programa (uts, mandel, fila) x política (static, ws) x
núcleos (1, 2, 4, 8) x 3 sementes com a TimingSimpleCPU = 72 execuções; mais
3 x 2 x 3 = 18 execuções de confirmação com a O3 em 4 núcleos.

Cada execução fica em  <saida>/<programa>_<cpu>_<politica>_c<N>_s<S>/  com:
  meta.json (parâmetros e estado), stats.txt, saida.txt (saída do programa),
  erro.txt (stderr do gem5). Execuções já concluídas são puladas ao rodar de
  novo (use --refazer para repeti-las), então dá para interromper e continuar.

Resultados: <saida>/resultados.csv, resumo.csv, alertas.txt e graficos/*.png.
"""
import argparse
import itertools
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import extrai_p01

# ---- fatores do experimento -------------------------------------------------
# nome -> [binário, parâmetros de tamanho...]   (CALIBRAR: 5 a 15 min com 1 núcleo)
PROGRAMAS = {
    "uts":    ["uts", "1000"],                          # filhos da raiz
    "mandel": ["mandel", "20", "250", "250", "1500"],   # bloco, largura, altura, iterações máx.
    "fila":   ["fila", "2000", "100", "100"],           # tarefas, fração pesada (milésimos), custo
}
POLITICAS = ["static", "ws"]
NUCLEOS = [1, 2, 4, 8]
SEMENTES = [1, 2, 3]
CPU_PRINCIPAL = "timing"
CPU_CONFIRMACAO, NUCLEOS_CONFIRMACAO = "o3", 4


def combinacoes(programas=None, nucleos=None, sementes=None, com_o3=True):
    """Produto cartesiano dos fatores, mais as execuções de confirmação com a O3."""
    programas = programas or list(PROGRAMAS)
    nucleos = nucleos or NUCLEOS
    sementes = sementes or SEMENTES
    combs = [dict(programa=p, politica=pol, nucleos=n, semente=s, cpu=CPU_PRINCIPAL)
             for p, pol, n, s in itertools.product(programas, POLITICAS, nucleos, sementes)]
    if com_o3:
        combs += [dict(programa=p, politica=pol, nucleos=NUCLEOS_CONFIRMACAO,
                       semente=s, cpu=CPU_CONFIRMACAO)
                  for p, pol, s in itertools.product(programas, POLITICAS, sementes)]
    return combs


def nome_execucao(c):
    return f'{c["programa"]}_{c["cpu"]}_{c["politica"]}_c{c["nucleos"]}_s{c["semente"]}'


def comando(c, args, diretorio):
    """Linha de comando do gem5 para uma execução (um comando por execução)."""
    binario, *extras = PROGRAMAS[c["programa"]]
    cmd = [str(args.gem5), "-d", str(diretorio.resolve()), str(args.config),
           "--cores", str(c["nucleos"]), "--policy", c["politica"],
           "--cpu", c["cpu"], "--seed", str(c["semente"])]
    if args.max_ticks:
        cmd += ["--max-ticks", str(args.max_ticks)]
    return cmd + ["--", str((Path(args.bin_dir) / binario).resolve())] + extras


def executa(c, args, raiz):
    """Roda uma combinação (ou reaproveita o resultado anterior) e devolve o meta."""
    d = raiz / nome_execucao(c)
    meta_path = d / "meta.json"
    if meta_path.exists() and not args.refazer:
        meta = json.loads(meta_path.read_text())
        if meta.get("status") == "ok":
            meta["reaproveitada"] = True
            return meta
    d.mkdir(parents=True, exist_ok=True)
    cmd = comando(c, args, d)
    inicio = time.time()
    try:
        with open(d / "saida.txt", "w") as out, open(d / "erro.txt", "w") as err:
            r = subprocess.run(cmd, stdout=out, stderr=err,
                               timeout=args.timeout or None)
        if r.returncode == 0 and (d / "stats.txt").exists():
            status = "ok"
        elif r.returncode == 2:
            status = "limite_de_ticks"       # não terminou antes de --max-ticks
        else:
            status = "falhou"
        codigo = r.returncode
    except subprocess.TimeoutExpired:
        status, codigo = "timeout", None
    meta = dict(c, status=status, codigo=codigo,
                segundos_relogio=round(time.time() - inicio, 1),
                comando=" ".join(cmd), reaproveitada=False)
    meta_path.write_text(json.dumps(meta, indent=2))
    return meta


def calcula_referencias(args, raiz, programas, sementes):
    """Referência sequencial (política 'sequencial', sem a biblioteca): roda
    NATIVAMENTE, uma vez por programa e semente. O caminho sequencial não executa
    nenhuma instrução m5, então o mesmo binário do gem5 pode ser usado."""
    caminho = raiz / "referencias.json"
    refs = json.loads(caminho.read_text()) if caminho.exists() else {}
    for prog in programas:
        binario, *extras = PROGRAMAS[prog]
        assinatura = " ".join(extras)
        for s in sementes:
            chave = f"{prog}|{s}"
            if refs.get(chave, {}).get("extras") == assinatura:
                continue
            r = subprocess.run([str(Path(args.bin_dir) / binario), "1", "sequencial",
                                str(s)] + extras, capture_output=True, text=True)
            resultado, tarefas = extrai_p01.le_saida_programa(r.stdout, prog)
            if resultado is None:
                sys.exit(f"Não consegui obter a referência de {prog} (semente {s}):\n{r.stderr}")
            refs[chave] = {"resultado": resultado, "tarefas": tarefas, "extras": assinatura}
    caminho.write_text(json.dumps(refs, indent=2))
    return refs


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--gem5", default="gem5-p01/build/X86/gem5.opt")
    ap.add_argument("--config", default=str(Path(__file__).with_name("sistema_p01.py")))
    ap.add_argument("--bin-dir", default="bin", help="onde estão uts, mandel e fila")
    ap.add_argument("--saida", default="resultados")
    ap.add_argument("--jobs", type=int, default=1, help="execuções em paralelo")
    ap.add_argument("--timeout", type=int, default=0,
                    help="limite de tempo de relógio por execução, em segundos")
    ap.add_argument("--max-ticks", type=int, default=0,
                    help="limite de ticks simulados por execução")
    ap.add_argument("--programas", nargs="+", choices=list(PROGRAMAS))
    ap.add_argument("--nucleos", nargs="+", type=int)
    ap.add_argument("--sementes", nargs="+", type=int)
    ap.add_argument("--sem-o3", action="store_true")
    ap.add_argument("--refazer", action="store_true", help="repete execuções concluídas")
    ap.add_argument("--dry-run", action="store_true", help="só lista os comandos")
    ap.add_argument("--so-extrai", action="store_true",
                    help="não roda nada: reprocessa os resultados já existentes")
    ap.add_argument("--sem-graficos", action="store_true")
    args = ap.parse_args()

    raiz = Path(args.saida)
    raiz.mkdir(parents=True, exist_ok=True)
    programas = args.programas or list(PROGRAMAS)
    sementes = args.sementes or SEMENTES
    combs = combinacoes(programas, args.nucleos, sementes, not args.sem_o3)

    if args.dry_run:
        for c in combs:
            print(" ".join(comando(c, args, raiz / nome_execucao(c))))
        print(f"# {len(combs)} execuções", file=sys.stderr)
        return

    refs = calcula_referencias(args, raiz, programas, sementes)

    if not args.so_extrai:
        total = len(combs)
        print(f"{total} execuções, {args.jobs} em paralelo", flush=True)
        feitas = 0
        inicio = time.time()
        with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
            futuros = {pool.submit(executa, c, args, raiz): c for c in combs}
            for f in as_completed(futuros):
                meta = f.result()
                feitas += 1
                marca = " (já existia)" if meta.get("reaproveitada") else \
                        f' ({meta["segundos_relogio"]}s)'
                print(f'[{feitas:3d}/{total}] {nome_execucao(futuros[f]):32s} '
                      f'{meta["status"]}{marca}', flush=True)
        print(f"concluído em {time.time() - inicio:.0f}s")

    linhas = extrai_p01.extrai_tudo(raiz, refs)
    n_ok = sum(l["status"] == "ok" for l in linhas)
    avisos = (raiz / "alertas.txt").read_text().strip().splitlines()
    print(f"{n_ok}/{len(linhas)} execuções ok; resultados em {raiz}/resultados.csv")
    print("ALERTAS:" if avisos and avisos[0] != "Nenhum alerta." else "Nenhum alerta.")
    if avisos and avisos[0] != "Nenhum alerta.":
        for a in avisos[:20]:
            print("  -", a)
        if len(avisos) > 20:
            print(f"  ... (+{len(avisos) - 20}; veja {raiz}/alertas.txt)")

    if not args.sem_graficos:
        try:
            import graficos_p01
            graficos_p01.gera(raiz)
        except ImportError as e:
            print(f"Gráficos não gerados ({e}). Instale matplotlib ou use --sem-graficos.")


if __name__ == "__main__":
    main()