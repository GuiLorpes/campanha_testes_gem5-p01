#!/usr/bin/env python3
"""
Extração dos resultados da campanha do Projeto 1.

Lê, de cada diretório de execução (criado por campanha_p01.py):
  - meta.json   : parâmetros da execução (programa, política, núcleos, ...)
  - stats.txt   : estatísticas do gem5 (usa só o PRIMEIRO bloco: é a região de
                  interesse, entre m5_reset_stats e m5_dump_stats; o segundo
                  bloco é o dump do fim da simulação e inclui o código depois da
                  região medida)
  - saida.txt   : saída do programa simulado (resultado e nº de tarefas)
e confere o resultado com a referência sequencial.

Gera, no diretório de resultados:
  resultados.csv : uma linha por execução
  resumo.csv     : média e desvio padrão sobre as sementes
  alertas.txt    : sinais de problema de implementação (seção 10.11 do livro)

Uso:  python3 extrai_p01.py resultados/
"""
import csv
import json
import math
import re
import statistics
import sys
from pathlib import Path

# ---- saída dos programas ---------------------------------------------------
PADRAO_RESULTADO = {
    "uts":    r"Nós da árvore:\s*(\d+)",
    "mandel": r"Soma das iterações:\s*(\d+)",
    "fila":   r"Soma dos resultados:\s*(\d+)",
}
PADRAO_TAREFAS = r"Tarefas executadas:\s*(\d+)"


def le_saida_programa(texto, programa):
    """Devolve (resultado, tarefas executadas) lidos da saída; None se faltar."""
    m = re.search(PADRAO_RESULTADO[programa], texto)
    t = re.search(PADRAO_TAREFAS, texto)
    return (int(m.group(1)) if m else None, int(t.group(1)) if t else None)


# ---- stats.txt -------------------------------------------------------------
def le_bloco_roi(caminho):
    """Primeiro bloco do stats.txt como {chave: valor float}."""
    stats = {}
    dentro = False
    with open(caminho, encoding="utf-8", errors="replace") as f:
        for linha in f:
            if "Begin Simulation Statistics" in linha:
                if dentro:          # segundo bloco: termina
                    break
                dentro = True
                continue
            if "End Simulation Statistics" in linha:
                break
            if not dentro or linha.startswith("-") or not linha.strip():
                continue
            partes = linha.split()
            if len(partes) < 2:
                continue
            try:
                stats[partes[0]] = float(partes[1])
            except ValueError:
                pass                # valor não numérico (ex.: "|")
    return stats


def soma_indices(stats, prefixo):
    """Soma dos elementos de um vetor (chave::0, ::1, ...). Se o vetor tiver
    ::total, usa esse valor. Devolve None se o vetor não existir."""
    if f"{prefixo}::total" in stats:
        return stats[f"{prefixo}::total"]
    valores = [v for k, v in stats.items()
               if re.fullmatch(re.escape(prefixo) + r"::\d+", k)]
    return sum(valores) if valores else None


def prefixos_cpu(stats):
    """['system.cpu0', 'system.cpu1', ...] (ou ['system.cpu'] com 1 CPU)."""
    achados = {m.group(1) for k in stats
               if (m := re.match(r"(system\.cpu\d*)\.numCycles$", k))}
    return sorted(achados, key=lambda s: int(re.sub(r"\D", "", s) or 0))


def divide(a, b):
    return a / b if (a is not None and b) else None


def metricas_stats(stats):
    """Métricas de uma execução a partir do bloco da região de interesse."""
    cpus = prefixos_cpu(stats)
    insts = stats.get("simInsts")
    ipcs = [stats[f"{c}.ipc"] for c in cpus if f"{c}.ipc" in stats]
    miss_l1d = sum(stats.get(f"{c}.dcache.overallMisses::total", 0) for c in cpus)
    miss_l2 = stats.get("system.l2.overallMisses::total")

    mon = "system.monitor"
    tem_monitor = f"{mon}.invalidEvents" in stats
    em_tarefa = soma_indices(stats, f"{mon}.instsInTask")
    fora = soma_indices(stats, f"{mon}.instsOutside")
    tentados = soma_indices(stats, f"{mon}.stealAttempts")
    ok = soma_indices(stats, f"{mon}.stealSuccesses")
    return {
        "ticks_roi": stats.get("simTicks"),
        "segundos_simulados": stats.get("simSeconds"),
        "segundos_host": stats.get("hostSeconds"),
        "instrucoes": insts,
        "ipc_medio": statistics.mean(ipcs) if ipcs else None,
        "mpki_l1d": divide(1000 * miss_l1d, insts),
        "mpki_l2": divide(1000 * miss_l2, insts) if miss_l2 is not None else None,
        "desequilibrio": stats.get(f"{mon}.imbalance") if tem_monitor else None,
        "roubos_tentados": tentados,
        "roubos_ok": ok,
        "taxa_roubo": divide(ok, tentados) if tentados else (0.0 if tem_monitor else None),
        "tarefas_monitor": soma_indices(stats, f"{mon}.tasksExecuted"),
        "fracao_fora": divide(fora, (em_tarefa or 0) + (fora or 0)),
        "eventos_invalidos": stats.get(f"{mon}.invalidEvents") if tem_monitor else None,
    }


# ---- uma execução ----------------------------------------------------------
def extrai_execucao(diretorio, referencias):
    d = Path(diretorio)
    meta = json.loads((d / "meta.json").read_text())
    linha = {k: meta[k] for k in ("programa", "cpu", "politica", "nucleos", "semente")}
    linha["status"] = meta.get("status", "?")
    linha["diretorio"] = d.name
    campos = ["ticks_roi", "segundos_simulados", "segundos_host", "instrucoes",
              "ipc_medio", "mpki_l1d", "mpki_l2", "desequilibrio",
              "roubos_tentados", "roubos_ok", "taxa_roubo", "tarefas_monitor",
              "fracao_fora", "eventos_invalidos"]
    for c in campos:
        linha[c] = None
    linha.update({"tarefas_programa": None, "resultado": None,
                  "correto": None, "conserva": None})
    stats_path = d / "stats.txt"
    saida_path = d / "saida.txt"
    if linha["status"] != "ok" or not stats_path.exists():
        return linha

    linha.update(metricas_stats(le_bloco_roi(stats_path)))

    if saida_path.exists():
        resultado, tarefas = le_saida_programa(
            saida_path.read_text(errors="replace"), meta["programa"])
        linha["resultado"], linha["tarefas_programa"] = resultado, tarefas
        ref = referencias.get(f'{meta["programa"]}|{meta["semente"]}')
        if ref is not None and resultado is not None:
            linha["correto"] = int(resultado == ref["resultado"])
        # conservação: o monitor viu tantas tarefas quanto o programa executou
        if linha["tarefas_monitor"] is not None and tarefas is not None:
            linha["conserva"] = int(linha["tarefas_monitor"] == tarefas)
    return linha


# ---- conjunto de execuções -------------------------------------------------
COLUNAS = ["programa", "cpu", "politica", "nucleos", "semente", "status",
           "ticks_roi", "speedup", "desequilibrio", "ipc_medio", "mpki_l1d",
           "mpki_l2", "roubos_tentados", "roubos_ok", "taxa_roubo",
           "fracao_fora", "tarefas_monitor", "tarefas_programa", "instrucoes",
           "eventos_invalidos", "resultado", "correto", "conserva",
           "segundos_simulados", "segundos_host", "diretorio"]


def acrescenta_speedup(linhas):
    """speedup = ticks com 1 núcleo / ticks com N núcleos, para a MESMA política,
    programa, CPU e semente (nos programas uts e fila a semente também define o
    problema, então cada semente é comparada com o seu próprio caso de 1 núcleo)."""
    base = {}
    for l in linhas:
        if l["nucleos"] == 1 and l["ticks_roi"]:
            base[(l["programa"], l["cpu"], l["politica"], l["semente"])] = l["ticks_roi"]
    for l in linhas:
        b = base.get((l["programa"], l["cpu"], l["politica"], l["semente"]))
        l["speedup"] = (b / l["ticks_roi"]) if (b and l["ticks_roi"]) else None


def extrai_tudo(raiz, referencias=None):
    raiz = Path(raiz)
    if referencias is None:
        caminho = raiz / "referencias.json"
        referencias = json.loads(caminho.read_text()) if caminho.exists() else {}
    linhas = [extrai_execucao(d.parent, referencias)
              for d in sorted(raiz.glob("*/meta.json"))]
    acrescenta_speedup(linhas)
    linhas.sort(key=lambda l: (l["programa"], l["cpu"], l["politica"],
                               l["nucleos"], l["semente"]))

    with open(raiz / "resultados.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(linhas)
    escreve_resumo(raiz / "resumo.csv", linhas)
    escreve_alertas(raiz / "alertas.txt", linhas)
    return linhas


def media_desvio(valores):
    v = [x for x in valores if x is not None and not math.isnan(x)]
    if not v:
        return None, None
    return statistics.mean(v), (statistics.stdev(v) if len(v) > 1 else 0.0)


METRICAS_RESUMO = ["ticks_roi", "speedup", "desequilibrio", "ipc_medio",
                   "mpki_l1d", "mpki_l2", "roubos_tentados", "roubos_ok",
                   "taxa_roubo", "fracao_fora"]


def escreve_resumo(caminho, linhas):
    grupos = {}
    for l in linhas:
        if l["status"] == "ok":
            grupos.setdefault((l["programa"], l["cpu"], l["politica"], l["nucleos"]), []).append(l)
    cab = ["programa", "cpu", "politica", "nucleos", "n_sementes"]
    for m in METRICAS_RESUMO:
        cab += [f"{m}_media", f"{m}_desvio"]
    with open(caminho, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(cab)
        for chave in sorted(grupos):
            ls = grupos[chave]
            linha = list(chave) + [len(ls)]
            for m in METRICAS_RESUMO:
                linha += list(media_desvio([l[m] for l in ls]))
            w.writerow(linha)


def escreve_alertas(caminho, linhas):
    """Sinais que indicam problema na implementação, e não resultado a interpretar."""
    avisos = []
    for l in linhas:
        nome = f'{l["programa"]} {l["cpu"]} {l["politica"]} {l["nucleos"]}n s{l["semente"]}'
        if l["status"] != "ok":
            avisos.append(f"{nome}: execução com status '{l['status']}'")
            continue
        if l["correto"] == 0:
            avisos.append(f"{nome}: RESULTADO DIFERENTE da referência sequencial")
        if l["correto"] is None:
            avisos.append(f"{nome}: sem referência para conferir o resultado")
        if l["conserva"] == 0:
            avisos.append(f"{nome}: tarefas do monitor ({l['tarefas_monitor']:.0f}) != tarefas do "
                          f"programa ({l['tarefas_programa']})")
        if l["eventos_invalidos"]:
            avisos.append(f"{nome}: {l['eventos_invalidos']:.0f} eventos inválidos no monitor")
        if l["speedup"] and l["speedup"] > l["nucleos"] * 1.05:
            avisos.append(f"{nome}: speedup {l['speedup']:.2f} MAIOR que o nº de núcleos "
                          f"(o trabalho das execuções não é o mesmo?)")
        if l["politica"] == "static" and l["roubos_ok"]:
            avisos.append(f"{nome}: roubos bem-sucedidos com a política estática")
        if l["nucleos"] <= 2 and (l["fracao_fora"] or 0) > 0.5:
            avisos.append(f"{nome}: {100 * l['fracao_fora']:.0f}% das instruções fora de tarefas "
                          f"com poucos núcleos")
    caminho.write_text("\n".join(avisos) + ("\n" if avisos else "Nenhum alerta.\n"))
    return avisos


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    ls = extrai_tudo(sys.argv[1])
    print(f"{len(ls)} execuções -> resultados.csv, resumo.csv, alertas.txt em {sys.argv[1]}")