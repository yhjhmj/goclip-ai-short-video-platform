"""Standalone dashboard for current or saved mixed-load JSON files."""

import json
import sys
from pathlib import Path

source = Path(sys.argv[1])
data = json.loads(source.read_text())
page = """<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>GoClip 压测报告</title>
<style>body{font:16px/1.6 system-ui;background:#edf3fa;color:#133158;max-width:1060px;margin:auto;padding:4%}section{background:white;border-radius:18px;padding:20px;overflow:auto;margin:20px 0}table{width:100%;white-space:nowrap;text-align:right;border-collapse:collapse}td,th{padding:9px;border-bottom:1px solid #edf3fa}button{background:#eef3ff;border:0;padding:10px 16px;border-radius:22px;margin:5px;cursor:pointer}button[aria-pressed=true]{background:#174bcc;color:white}meter{width:100px}small{color:#45688a}</style>
<h1>GoClip · 混合负载</h1><small>Windows 本地实验 · 闭环并发 · 耗时包含等待与网络</small><section id="steps"></section><section id="detail"></section><section id="resources"></section><script>
const runs=DATA;
const table=(cols,rows)=>`<table><tr>${cols.map(x=>`<th>${x}</th>`).join('')}</tr>${rows.map(r=>`<tr>${r.map(c=>`<td>${c}</td>`).join('')}</tr>`).join('')}</table>`;
function show(i){const r=runs[i],s=r.samples,peak=Math.max(...Object.values(r.ms).map(x=>x.p99));
document.getElementById('steps').innerHTML=runs.map((v,j)=>`<button aria-pressed="${i===j}" onclick="show(${j})">${v.clients} 并发</button>`).join('')+`<h2>${r.qps} 请求/秒 · ${r.requests} 次请求 · 错误率 ${(r.error_rate*100).toFixed(2)}%</h2>发压 ${r.window} 秒，含收尾 ${r.elapsed} 秒　${Object.entries(r.errors).join(' ')}`;
document.getElementById('detail').innerHTML='<h2>接口耗时 / ms</h2>'+table(['接口','样本','P50','P95','P99','相对 P95'],Object.entries(r.ms).map(([k,v])=>[k,v.n,v.p50,v.p95,v.p99,`<meter max="${peak}" value="${v.p95}"></meter>`]));
document.getElementById('resources').innerHTML='<h2>主机与数据库采样</h2>'+table(['秒','CPU %','内存 %','在途','占用连接','取连接 >50ms 累计','行锁等待累计','排队任务','执行中'],s.map(v=>[v.elapsed,v.host_cpu,v.host_ram,v.goclip_active??v.sample_error,v.goclip_pool_busy??"–",v.goclip_slow_acquires??'–',v.Innodb_row_lock_waits,v.queued||0,v.running||0]));}
show(0)</script></html>"""
source.with_suffix(".html").write_text(
    page.replace("DATA", json.dumps(data).replace("<", r"\u003c")), encoding="utf8"
)
