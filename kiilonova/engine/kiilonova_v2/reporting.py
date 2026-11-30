"""Reporte HTML generado EXCLUSIVAMENTE desde el JSON real de la corrida."""
from __future__ import annotations

import html
from pathlib import Path

from .persistence import atomic_write_text


def _fmt(v) -> str:
    if v is None:
        return "NO_APLICA"
    if isinstance(v, float):
        return f"{v * 100:.1f}%"
    return html.escape(str(v))


def generar_html(doc: dict, ruta: Path) -> str:
    ev = doc["evaluacion_externa"]
    met = ev["metricas"]
    mc = met["matriz_confusion"]
    filas = []
    for c in ev["casos"]:
        filas.append(
            f"<tr><td>{html.escape(c['sku'])}</td><td class='v-{c['veredicto']}'>{c['veredicto']}</td>"
            f"<td>{_fmt(c.get('gt_escenario'))}</td><td>{_fmt(c.get('matriz'))}</td>"
            f"<td>{_fmt(c.get('causa_raiz_ok'))}</td><td>{_fmt(c.get('origen_ok'))}</td>"
            f"<td>{_fmt(c.get('persistencia_t48_ok'))}</td><td>{_fmt(c.get('anti_regresion_ok'))}</td></tr>")
    metr = []
    for k in ("precision", "recall", "specificity", "accuracy_deteccion", "tasa_falsos_negativos",
              "tasa_falsos_positivos", "exactitud_escenario", "exactitud_causa_raiz", "tasa_correccion_integral",
              "tasa_regresion", "porcentaje_no_verificable", "tasa_fallos_tecnicos_llm"):
        m = met[k]
        den = m.get("denominador")
        metr.append(f"<tr><td>{k}</td><td>{_fmt(m.get('valor'))}</td><td>{'' if den is None else den}</td></tr>")
    lim = "".join(f"<li>{html.escape(x)}</li>" for x in doc["advertencias_y_limitaciones"])
    texto = f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><title>Reporte V2 {doc['run_id'][:8]}</title>
<style>body{{font-family:Inter,system-ui,sans-serif;background:#070B14;color:#E2E8F0;padding:24px}}
table{{border-collapse:collapse;width:100%;margin:12px 0}}td,th{{border:1px solid #1e293b;padding:6px 8px;font-size:13px}}
th{{background:#0E1525;text-align:left}}.v-PASS{{color:#10B981}}.v-FAIL{{color:#F43F5E}}.v-NO_VERIFICABLE{{color:#F59E0B}}
.banner{{background:#F59E0B22;border:1px solid #F59E0B;padding:8px 12px;border-radius:6px}}code{{font-family:'JetBrains Mono',monospace}}</style>
</head><body>
<div class="banner">SIMULACIÓN / DATOS SINTÉTICOS — generado desde <code>resultados_v2.json</code> de la corrida <code>{doc['run_id']}</code>.</div>
<h1>Reporte de validación V2 — veredicto externo: <span class="v-{ev['veredicto_global']}">{ev['veredicto_global']}</span></h1>
<p>Modo {html.escape(doc['execution_mode'])} · {len(doc['casos'])} casos · LLM {html.escape(doc['llm']['provider'])} / {html.escape(doc['llm']['model'])} ·
dataset {html.escape(doc['dataset']['dataset_version'])} checksum <code>{doc['dataset']['dataset_checksum'][:16]}</code> ·
duración real {doc['duration_ms']:.0f} ms · Ground Truth disponible: {ev['ground_truth']['disponible']}</p>
<h2>Matriz de confusión (detección)</h2><table><tr><th>TP</th><th>FP</th><th>TN</th><th>FN</th></tr>
<tr><td>{mc['TP']}</td><td>{mc['FP']}</td><td>{mc['TN']}</td><td>{mc['FN']}</td></tr></table>
<h2>Métricas</h2><table><tr><th>Métrica</th><th>Valor</th><th>Denominador</th></tr>{''.join(metr)}</table>
<h2>Casos</h2><table><tr><th>SKU</th><th>Veredicto</th><th>Escenario GT</th><th>Matriz</th><th>Causa raíz</th><th>Origen</th><th>Persistencia T+48</th><th>Anti-regresión</th></tr>{''.join(filas)}</table>
<h2>Grafo registrado</h2><p>{', '.join(doc['grafo']['nodos_registrados'])}</p>
<h2>Limitaciones</h2><ul>{lim}</ul></body></html>"""
    atomic_write_text(Path(ruta), texto)
    return texto
