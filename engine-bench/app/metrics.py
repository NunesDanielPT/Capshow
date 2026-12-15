"""Word error rate, per-word delay and the HTML report."""
import html
import re
from difflib import SequenceMatcher

import numpy as np

from engines import norm


def split(words):
    """Hyphens: "bem-vindos" and "bem vindos" must count as the same words."""
    return [p for w in words for p in re.split(r"(?<=[-–])", w) if norm(p)]


def clean(words):
    return [norm(w) for w in split(words)]


def wer(reference, hypothesis):
    r, h = clean(reference), clean(hypothesis)
    if not r:
        return None
    row = list(range(len(h) + 1))
    for i, a in enumerate(r, 1):
        diag, row[0] = row[0], i
        for j, b in enumerate(h, 1):
            diag, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, diag + (a != b))
    return 100 * row[-1] / len(r)


def delays(timed_reference, shown):
    """Seconds between a word ending in the audio and appearing on screen."""
    ref = [(norm(t), end) for t, _, end in timed_reference if norm(t)]
    got = [(norm(t), at) for t, at in shown if norm(t)]
    m = SequenceMatcher(None, [r[0] for r in ref], [g[0] for g in got], autojunk=False)
    out = []
    for b in m.get_matching_blocks():
        if b.size >= 2:  # isolated matches are often a different occurrence of the word
            out += [got[b.b + k][1] - ref[b.a + k][1] for k in range(b.size)]
    return np.array(out)


def marked(reference, hypothesis):
    """Hypothesis as HTML, highlighting what differs from the reference."""
    ref = clean(reference)
    hyp = split(hypothesis)
    m = SequenceMatcher(None, ref, [norm(w) for w in hyp], autojunk=False)
    out = []
    for op, a1, a2, b1, b2 in m.get_opcodes():
        text = html.escape(" ".join(hyp[b1:b2]))
        if op == "equal":
            out.append(text)
        else:
            missed = html.escape(" ".join(ref[a1:a2])) or "(nada)"
            out.append(f'<mark title="Referência: {missed}">{text or "▯"}</mark>')
    return " ".join(out)


def num(v, unit="", digits=1):
    return "–" if v is None else f"{v:.{digits}f}".replace(".", ",") + unit


CSS = """body{font:16px/1.55 system-ui,sans-serif;max-width:1000px;margin:32px auto;padding:0 16px;color:#1d2226;background:#fff}
table{border-collapse:collapse;width:100%;margin:16px 0}th,td{padding:8px 10px;border-bottom:1px solid #d5dade;text-align:right}
th:nth-child(-n+2),td:nth-child(-n+2){text-align:left}mark{background:#ffd9a0;border-radius:3px;padding:0 2px}
.n{background:#eef3f6;padding:12px 16px;border-radius:6px}summary{cursor:pointer;font-weight:600;margin:10px 0}"""


def report(results, gpu):
    h = [f"<!doctype html><html lang=pt-PT><meta charset=utf-8><title>CAPSHOW - teste dos motores</title><style>{CSS}</style>",
         f"<h1>CAPSHOW: teste dos motores</h1><p>Máquina: {html.escape(gpu)}</p>"]
    for clip in results:
        h.append(f"<h2>{html.escape(clip['file'])} ({clip['lang'].upper()}, {num(clip['seconds'] / 60)} min)</h2>")
        ok = clip["corrected"]
        if not ok:
            h.append("<p class=n>A referência ainda não foi corrigida, por isso <b>não há percentagem de erros</b>. "
                     f"Corrige <b>{html.escape(clip['ref_file'])}</b> a ouvir o áudio e usa Recalcular (3-recalcular.bat).</p>")
        h.append("<table><tr><th>Motor<th>Modo<th>Palavras erradas<th>Atraso típico<th>Atraso nos piores 10%<th>Memória da GPU</tr>")
        for r in clip["runs"]:
            if r.get("error"):
                h.append(f"<tr><td>{html.escape(r['engine'])}<td>{r['mode']}<td colspan=4>Falhou: {html.escape(r['error'])}</tr>")
                continue
            e = wer(clip["reference"], [w[0] for w in r["words"]]) if ok else None
            h.append(f"<tr><td>{html.escape(r['engine'])}<td>{r['mode']}<td>{num(e, '%')}<td>{num(r['median'], ' s')}"
                     f"<td>{num(r['p90'], ' s')}<td>{num(r['vram'], ' GB')}</tr>")
        h.append("</table>")
        for r in clip["runs"]:
            if not r.get("error"):
                words = [w[0] for w in r["words"]]
                text = marked(clip["reference"], words) if ok else html.escape(" ".join(words))
                h.append(f"<details><summary>{html.escape(r['engine'])}, {r['mode']}</summary><p>{text}</p></details>")
    h.append("<h2>Como ler</h2><ul><li>O atraso vai do fim da palavra no áudio até ela aparecer. O fim da palavra é estimado.</li>"
             "<li>Números contam como erro se um lado escreve “20” e o outro “vinte”.</li>"
             "<li>A memória é a reservada pelo motor; o Windows e o driver usam mais algumas centenas de MB.</li>"
             "<li>O Nemotron olha no máximo 1,1 s para a frente, por isso o modo fiável dele fica abaixo dos 3 s.</li>"
             "<li>O rascunho da referência é feito por um Whisper. Se não for bem corrigido, favorece os motores Whisper.</li></ul>")
    return "\n".join(h)
