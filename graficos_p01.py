#!/usr/bin/env python3
"""
Gráficos da campanha do Projeto 1, a partir de <resultados>/resultados.csv.
Barras de erro = desvio padrão sobre as sementes (seção 3.9 do livro).

  1_speedup.png        speedup x núcleos, uma curva por política, um painel por programa
  2_desequilibrio.png  desequilíbrio x núcleos, mesmo formato
  3_roubos_ok.png      roubos bem-sucedidos x núcleos, uma curva por programa (ws)
  4_fracao_fora.png    fração de instruções fora de tarefas x núcleos
  5_confirmacao_o3.png tempo do roubo / tempo da estática em 4 núcleos: CPU simples x O3

Uso:  python3 graficos_p01.py resultados/
"""
import csv
import statistics
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ESTILO = {"static": dict(cor="tab:blue", marcador="o", rotulo="estática"),
          "ws":     dict(cor="tab:orange", marcador="s", rotulo="roubo de tarefas")}
NUMERICAS = ["nucleos", "semente", "ticks_roi", "speedup", "desequilibrio",
             "roubos_tentados", "roubos_ok", "fracao_fora", "ipc_medio",
             "mpki_l1d", "mpki_l2"]


def carrega(raiz):
    linhas = []
    with open(Path(raiz) / "resultados.csv") as f:
        for l in csv.DictReader(f):
            if l["status"] != "ok":
                continue
            for k in NUMERICAS:
                l[k] = float(l[k]) if l.get(k) not in (None, "") else None
            l["nucleos"] = int(l["nucleos"])
            linhas.append(l)
    return linhas


def media_desvio(valores):
    v = [x for x in valores if x is not None]
    if not v:
        return None, None
    return statistics.mean(v), (statistics.stdev(v) if len(v) > 1 else 0.0)


def serie(linhas, programa, politica, metrica, cpu="timing"):
    """[(nucleos, media, desvio)] da métrica, agregando as sementes."""
    por_n = {}
    for l in linhas:
        if (l["programa"], l["politica"], l["cpu"]) == (programa, politica, cpu):
            por_n.setdefault(l["nucleos"], []).append(l[metrica])
    saida = []
    for n in sorted(por_n):
        m, d = media_desvio(por_n[n])
        if m is not None:
            saida.append((n, m, d))
    return saida


def eixo_nucleos(ax, nucleos):
    ax.set_xscale("log", base=2)
    ax.set_xticks(nucleos)
    ax.set_xticklabels([str(n) for n in nucleos])
    ax.set_xlabel("núcleos")
    ax.grid(alpha=0.3)


def painel_por_programa(linhas, metrica, rotulo_y, titulo, arquivo, ideal=False):
    programas = sorted({l["programa"] for l in linhas})
    nucleos = sorted({l["nucleos"] for l in linhas if l["cpu"] == "timing"})
    if not programas or not nucleos:
        return
    fig, eixos = plt.subplots(1, len(programas), figsize=(4.4 * len(programas), 3.8),
                              squeeze=False)
    for ax, prog in zip(eixos[0], programas):
        for pol, est in ESTILO.items():
            s = serie(linhas, prog, pol, metrica)
            if not s:
                continue
            ax.errorbar([x[0] for x in s], [x[1] for x in s], yerr=[x[2] for x in s],
                        color=est["cor"], marker=est["marcador"], capsize=3,
                        label=est["rotulo"])
        if ideal:
            ax.plot(nucleos, nucleos, "k:", label="ideal")
        eixo_nucleos(ax, nucleos)
        ax.set_title(prog)
    eixos[0][0].set_ylabel(rotulo_y)
    eixos[0][-1].legend(fontsize=8)
    fig.suptitle(titulo)
    fig.tight_layout()
    fig.savefig(arquivo, dpi=150)
    plt.close(fig)


def grafico_roubos(linhas, arquivo):
    programas = sorted({l["programa"] for l in linhas})
    nucleos = sorted({l["nucleos"] for l in linhas if l["cpu"] == "timing"})
    fig, ax = plt.subplots(figsize=(5.2, 3.8))
    for prog in programas:
        s = serie(linhas, prog, "ws", "roubos_ok")
        if s:
            ax.errorbar([x[0] for x in s], [x[1] for x in s], yerr=[x[2] for x in s],
                        marker="o", capsize=3, label=prog)
    eixo_nucleos(ax, nucleos)
    ax.set_ylabel("roubos bem-sucedidos")
    ax.set_title("Roubos bem-sucedidos (política de roubo)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(arquivo, dpi=150)
    plt.close(fig)


def grafico_o3(linhas, arquivo):
    """Razão tempo(roubo)/tempo(estática) em 4 núcleos, por semente, para as duas CPUs.
    Abaixo de 1 o roubo é mais rápido. Responde à pergunta 7: a conclusão muda de sinal?"""
    dados = {}
    for l in linhas:
        if l["nucleos"] == 4:
            dados.setdefault((l["programa"], l["cpu"], l["semente"]), {})[l["politica"]] = l["ticks_roi"]
    programas = sorted({k[0] for k in dados})
    cpus = [c for c in ("timing", "o3") if any(k[1] == c for k in dados)]
    if len(cpus) < 2:
        return
    fig, ax = plt.subplots(figsize=(5.6, 3.8))
    largura = 0.36
    for i, cpu in enumerate(cpus):
        medias, desvios = [], []
        for prog in programas:
            razoes = [v["ws"] / v["static"] for (p, c, s), v in dados.items()
                      if p == prog and c == cpu and v.get("ws") and v.get("static")]
            m, d = media_desvio(razoes)
            medias.append(m or 0)
            desvios.append(d or 0)
        ax.bar([x + (i - 0.5) * largura for x in range(len(programas))], medias,
               largura, yerr=desvios, capsize=3,
               label="CPU simples (Timing)" if cpu == "timing" else "O3")
    ax.axhline(1.0, color="k", ls=":")
    ax.set_xticks(range(len(programas)))
    ax.set_xticklabels(programas)
    ax.set_ylabel("tempo(roubo) / tempo(estática)")
    ax.set_title("Confirmação com a O3 (4 núcleos)")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(arquivo, dpi=150)
    plt.close(fig)


def gera(raiz):
    raiz = Path(raiz)
    saida = raiz / "graficos"
    saida.mkdir(exist_ok=True)
    linhas = carrega(raiz)
    if not linhas:
        print("Sem execuções ok para plotar.")
        return
    painel_por_programa(linhas, "speedup", "speedup",
                        "Speedup em relação a 1 núcleo da mesma política",
                        saida / "1_speedup.png", ideal=True)
    painel_por_programa(linhas, "desequilibrio", "desequilíbrio (máx / média)",
                        "Desequilíbrio de trabalho entre os núcleos",
                        saida / "2_desequilibrio.png")
    grafico_roubos(linhas, saida / "3_roubos_ok.png")
    painel_por_programa(linhas, "fracao_fora", "fração das instruções fora de tarefas",
                        "Custo do escalonador: instruções fora de tarefas",
                        saida / "4_fracao_fora.png")
    grafico_o3(linhas, saida / "5_confirmacao_o3.png")
    print(f"gráficos em {saida}/")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    gera(sys.argv[1])