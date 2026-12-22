const money = new Intl.NumberFormat("pt-BR", {style: "currency", currency: "BRL"});
const number = new Intl.NumberFormat("pt-BR");
const $ = id => document.getElementById(id);
const calendarDate = new Intl.DateTimeFormat("pt-BR", {dateStyle:"short", timeZone:"UTC"});
const brazilDate = new Intl.DateTimeFormat("pt-BR", {
  timeZone:"America/Sao_Paulo", year:"numeric", month:"2-digit", day:"2-digit"
});
const dayNumber = value => Date.parse(value+"T00:00:00Z") / 86_400_000;
const date = value => {
  const day = typeof value === "string" && value.slice(0,10);
  return /^\d{4}-\d{2}-\d{2}$/.test(day) && Number.isFinite(dayNumber(day))
    ? calendarDate.format(new Date(day+"T00:00:00Z")) : "—";
};
function calendarDay(instant) {
  const parts=Object.fromEntries(brazilDate.formatToParts(instant).map(part=>[part.type,part.value]));
  return [parts.year,parts.month,parts.day].join("-");
}
function deadline(value, now=new Date()) {
  const missing={kind:"unknown",label:"Sem prazo informado"};
  if (date(value)==="—") return missing;
  let day=value.slice(0,10);
  let closed=false;
  if (value.length>10) {
    const zoned=/(?:Z|[+-]\d{2}:?\d{2})$/i.test(value);
    const instant=Date.parse(zoned ? value : value+"-03:00");
    if (!Number.isFinite(instant)) return missing;
    day=calendarDay(new Date(instant));
    closed=instant<=now.getTime();
  }
  const days=dayNumber(day)-dayNumber(calendarDay(now));
  if (closed || days<0) return {kind:"closed",label:"Encerrada"};
  if (days===0) return {kind:"today",label:"Encerra hoje"};
  return {kind:"open",label:days===1 ? "Falta 1 dia" : `Faltam ${number.format(days)} dias`};
}
const modalities = {"6":"Pregão eletrônico","8":"Dispensa de licitação","4":"Concorrência eletrônica"};
const emptyReports = {pncp:{publicacoes:[]},cve:{stack:[]},seo:{resultados:[]}};
const publicOptions = {
  pncp:{SP:"São Paulo",RJ:"Rio de Janeiro"},
  seo:{bcb:"Banco Central do Brasil",ibge:"IBGE",govbr:"Gov.br",python:"Python.org",wikipedia:"Wikipédia em português"},
};
const seoUnavailable = "Não foi possível auditar este endereço ou o relatório ainda não foi gerado.";
const emptyManifest = "Nenhum pacote válido foi encontrado. Envie ou cole um requirements.txt ou package.json com dependências.";
const abbreviations = {
  PNCP:"Portal Nacional de Contratações Públicas",
  OSV:"Open Source Vulnerabilities (Base Aberta de Vulnerabilidades)",
  CVE:"Common Vulnerabilities and Exposures (Vulnerabilidades e Exposição Comuns)",
};
const publicSelection = {pncp:"SP",seo:"bcb"};
const initialPackages = [
  {name:"pandas",ecosystem:"PyPI"},{name:"fastapi",ecosystem:"PyPI"},
  {name:"requests",ecosystem:"PyPI"},{name:"vite",ecosystem:"npm"},
];
const cell = (main, sub, url) => ({main,sub,url});
const list = (value, separator) => Array.isArray(value) ? value.join(separator) : "";
const detail = (label,value,url) => ({label,value,url});
const severity = {critical:"CRÍTICA",high:"ALTA",moderate:"MÉDIA",low:"BAIXA",unknown:"Indisponível"};
const cash = value => Number.isFinite(value) ? money.format(value) : "—";
function rankBuyers(records) {
  const buyers = new Map();
  for (const {orgao,cnpj} of records) {
    if (!orgao) continue;
    const key = cnpj || orgao;
    const buyer = buyers.get(key) ?? {orgao,total:0};
    buyer.total++;
    buyers.set(key,buyer);
  }
  return [...buyers.values()].sort((a,b)=>b.total-a.total || a.orgao.localeCompare(b.orgao,"pt-BR"));
}
const configs = {
  pncp:{
    source:"Portal Nacional de Contratações Públicas (PNCP)", title:"Licitações de TI", desc:"Veja o que os órgãos públicos compram, os valores estimados e os prazos para enviar propostas.",
    heading:"Publicações", columns:["Objeto e órgão","Valor estimado","Publicação","Fim das propostas"],
    filters:{all:"Todos os valores", known:"Com estimativa", unknown:"Sem estimativa"},
    valid:d=>Array.isArray(d.publicacoes) && d.publicacoes.every(r=>r && typeof r.objeto==="string"),
    rows:d=>d.publicacoes.map(r=>({kind:Number.isFinite(r.valor_estimado_brl)?"known":"unknown", cells:[
      cell(r.objeto,[r.orgao,r.municipio,r.uf,modalities[r.modalidade_id]??r.modalidade].filter(Boolean).join(" · ")),
      cell(cash(r.valor_estimado_brl)),cell(date(r.publicacao)),{...cell(date(r.fim_das_propostas)),deadline:true}
    ], record:r})),
    detail:r=>[
      detail("Órgão",r.orgao),detail("CNPJ do órgão",r.cnpj),detail("Município",[r.municipio,r.uf].filter(Boolean).join(" · ")),
      detail("Modalidade",modalities[r.modalidade_id]??r.modalidade),detail("Situação",r.situacao),
      detail("Fim das propostas",[date(r.fim_das_propostas),deadline(r.fim_das_propostas).label].join(" · ")),
      detail("Valor estimado",cash(r.valor_estimado_brl)),detail("Valor homologado",cash(r.valor_homologado_brl)),
      detail("Categorias",list(r.categorias,", ")),detail("Termos encontrados",list(r.termos_encontrados,", ")),
      detail("Fonte",r.edital?"Abrir edital no PNCP":"",r.edital)
    ],
    stats:d=>{
      const rows=d.publicacoes, values=rows.map(r=>r.valor_estimado_brl).filter(Number.isFinite);
      const orgaos=rankBuyers(rows);
      const [maior]=orgaos;
      const total=values.reduce((a,b)=>a+b,0);
      return [["Publicações",rows.length],["Órgãos compradores",orgaos.length],
        ["Total estimado",values.length?cash(total):"—"],["Ticket médio",values.length?cash(total/values.length):"—"],
        ["Órgão com maior volume",maior?.orgao??"—",maior ? `${number.format(maior.total)} publicações` : null]];

    },
  },
  cve:{
    source:"Open Source Vulnerabilities, Base Aberta de Vulnerabilidades (OSV)", title:"Monitor de vulnerabilidades", desc:"Consulte avisos por pacote e veja identificadores do catálogo Common Vulnerabilities and Exposures, Vulnerabilidades e Exposição Comuns (CVE). Informe a versão instalada para verificar quais avisos se aplicam.",
    heading:"Pacotes e avisos", breakdown:"Distribuição dos registros", columns:["Pacote e versão","Aviso","Resumo","Versões de correção"],
    filters:{all:"Todos os pacotes", recent:"Avisos da semana", older:"Avisos anteriores", clear:"Sem aviso"},
    valid:d=>Array.isArray(d.stack) && d.stack.every(r=>r?.pacote && typeof r.pacote.name==="string" &&
      Array.isArray(r.avisos) && r.avisos.every(a=>a && typeof a.aviso==="string")),
    rows:d=>d.stack.flatMap(({pacote:p,avisos})=>(avisos.length?avisos:[null]).map(a=>({
      kind:a?(a.publicado_ou_atualizado_na_semana?"recent":"older"):"clear", cells:[
        cell(p.name,[p.ecosystem,p.version || "Histórico do pacote"].filter(Boolean).join(" · ")),
        {...cell(a?.aviso??"Sem aviso",list(a?.cves," · "),a?.fonte??a?.referencias?.[0]), severity:a?.severidade},
        cell(a?.resumo),cell(list(a?.versoes_de_correcao_informadas,", ")||"—")
      ], record:{p,a}
    }))),
    detail:({p,a})=>[
      detail("Versão instalada",p.version),detail("Ecossistema",p.ecosystem),
      detail("Aviso",a?.aviso??"Sem aviso"),detail("Severidade",severity[a?.severidade]),
      detail("Identificadores",list(a?.cves,", ")),detail("Resumo",a?.resumo),
      detail("Versões de correção",list(a?.versoes_de_correcao_informadas,", ")),
      detail("Ação",a?.acao==="revisar_correcao"?"Revisar as versões de correção publicadas.":a?.acao==="investigar"?"Investigar o aviso e as alternativas de atualização.":""),
      detail("Fonte",a?.fonte?"Abrir aviso na OSV":"",a?.fonte)
    ],
    stats:d=>{
      const avisos=d.stack.flatMap(r=>r.avisos);
      return [["Pacotes",d.stack.length],["Avisos encontrados",new Set(avisos.map(a=>a.aviso)).size],
        ["Nesta semana",new Set(avisos.filter(a=>a.publicado_ou_atualizado_na_semana).map(a=>a.aviso)).size]];
    },
  },
  seo:{
    source:"Auditoria técnica de sites", title:"Auditoria de SEO", desc:"Verifica meta tags (título e descrição das páginas), links quebrados, cabeçalhos de segurança HTTP, certificado TLS/SSL da conexão segura e registro de domínio via RDAP/WHOIS.",
    heading:"URLs verificadas", breakdown:"Saúde das URLs", columns:["URL","HTTP","Resultado"],
    filters:{all:"Todas as URLs", issue:"Com problemas", clear:"Sem problemas"},
    valid:d=>Array.isArray(d.resultados) && d.resultados.every(r=>typeof r?.url==="string" && Array.isArray(r.problemas)),
    rows:d=>d.resultados.map(r=>({kind:r.problemas.length?"issue":"clear", cells:[
      cell(r.url,r.metadados?.titulo,r.url),cell(r.status_http),
      cell(r.problemas.length ? r.problemas.join(" · ") : "Sem problemas",r.redireciona_para??r.detalhe)
    ], record:r})),
    detail:r=>[
      detail("URL",r.url,r.url),detail("Código HTTP",r.status_http),
      detail("Título",r.metadados?.titulo),detail("Meta description",r.metadados?.descricao),
      detail("Idioma",r.metadados?.idioma),detail("Canonical",list(r.metadados?.canonicas,", ")),
      detail("Destino",r.redireciona_para,r.redireciona_para),
      ...(Array.isArray(r.referenciado_por)?r.referenciado_por.map(url=>detail("Referenciado por",url,url)):[])
    ],
    stats:d=>[["URLs verificadas",d.resultados.length],["Com problemas",d.resultados.filter(r=>r.problemas.length).length],
      ["Links quebrados",d.resultados.filter(r=>[404,410].includes(r.status_http)).length]],
  },
};

let active, rows, visible, backendAvailable;
let backendProbe;
const reports = Object.create(null);
const requests = Object.create(null);
const timestamp = new Intl.DateTimeFormat("pt-BR", {dateStyle:"short", timeStyle:"medium"});
const apiBase = new URL("api/",document.baseURI);
const loopback = ["localhost","127.0.0.1"].includes(location.hostname);
function detectBackend() {
  if (!loopback) {
    backendAvailable=false;
    return Promise.resolve(false);
  }
  if (!backendProbe) {
    backendProbe = fetch(new URL("health",apiBase),{cache:"no-store",signal:AbortSignal.timeout(2500)})
      .then(async response=>response.ok && (await response.json()).servico==="observatorio")
      .catch(()=>false)
      .then(available=>{
        backendAvailable=available;
        backendProbe=null;
        return available;
      });
  }
  return backendProbe;
}
const element = (tag,text) => Object.assign(document.createElement(tag),{textContent:text??""});
function explainAbbreviations(target, text) {
  target.replaceChildren(...text.split(/\b(PNCP|OSV|CVE)\b/).map(part=>
    Object.hasOwn(abbreviations,part)
      ? Object.assign(element("abbr",part),{title:abbreviations[part]}) : part));
}

function safeLink(value) {
  try {
    const url = new URL(value);
    return ["http:","https:"].includes(url.protocol) && !url.username && !url.password ? url.href : null;
  } catch { return null; }
}

function appendValue(parent,value,url) {
  const href=safeLink(url);
  const content=element(href?"a":"span",value??"—");
  if (href) Object.assign(content,{href,target:"_blank",rel:"noopener noreferrer"});
  parent.append(content);
}

function appendFacts(parent, entries) {
  const facts=element("dl");
  facts.className="detail-facts";
  for (const [label,value,url] of entries) {
    const group=element("div"), dd=element("dd");
    appendValue(dd,value,url);
    group.append(element("dt",label),dd);
    facts.append(group);
  }
  parent.append(facts);
}

function renderDomain(data) {
  const card=$("domain-card");
  card.hidden=active!=="seo" || !data;
  if (card.hidden) return;
  const {registro={},tls={},cabecalhos,indice,selo,avisos=[]}=data;
  const score=$("domain-score");
  score.textContent=indice==null ? "Índice indisponível" : `${indice}/100 · ${selo}`;
  score.dataset.level=selo;
  const body=$("domain-data");
  body.replaceChildren();
  const record=element("section"), certificate=element("section"), http=element("section");
  record.append(element("h4","Registro do domínio (RDAP/WHOIS)"));
  appendFacts(record,[
    ["Domínio",registro.dominio,registro.fonte],["Titular / empresa",registro.titular ?? "Não divulgado"],
    ["Documento",registro.documento ?? "Não divulgado"],["Criação",date(registro.criacao)],
    ["Expiração",date(registro.expiracao)],["Status",list(registro.status,", ") || "Indisponível"],
  ]);
  if (registro.erro) record.append(element("p",registro.erro));
  certificate.append(element("h4","Certificado TLS/SSL"));
  appendFacts(certificate,[
    ["Status",{valido:"Válido",invalido:"Inválido",indisponivel:"Indisponível"}[tls.status]],
    ["Emissor",tls.emissor],["Válido desde",date(tls.valido_de)],["Válido até",date(tls.valido_ate)],
    ["Dias restantes",tls.dias_restantes],
  ]);
  if (tls.erro) certificate.append(element("p",tls.erro));
  http.append(element("h4","Cabeçalhos de segurança HTTP"));
  if (cabecalhos) appendFacts(http,Object.entries(cabecalhos).map(([nome,presente])=>[nome,presente?"Presente":"Ausente"]));
  else http.append(element("p","Cabeçalhos indisponíveis."));
  body.append(record,certificate,http);
  const note=element("p",[...avisos,"O índice resume sinais técnicos do domínio."].join(" "));
  note.className="domain-note";
  body.append(note);
}

function updateBlock(command) {
  const section=element("section");
  section.className="update-command";
  const pre=element("pre"), code=element("code",command);
  pre.append(code);
  const button=Object.assign(element("button","Copiar comando"),{type:"button"});
  const status=element("p");
  status.setAttribute("role","status");
  button.addEventListener("click",async()=>{
    try {
      await navigator.clipboard.writeText(command);
      status.textContent="Comando copiado.";
    } catch {
      const range=document.createRange();
      range.selectNodeContents(code);
      const selection=window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      status.textContent="Comando selecionado para copiar.";
    }
  });
  section.append(element("h3","Comando de atualização"),pre,button,status,
    element("p","Confira a versão instalada após atualizar e consulte a OSV novamente."));
  return section;
}

function openRecord(row) {
  const config=configs[active];
  $("detail-source").textContent=config.title;
  $("detail-title").textContent=active==="pncp" ? "Detalhes da licitação" : row.cells[0].main;
  const facts=element("dl");
  facts.className="detail-facts";
  for (const item of config.detail(row.record)) {
    if (item.value==null || item.value==="") continue;
    const group=element("div");
    const value=element("dd");
    appendValue(value,item.value,item.url);
    group.append(element("dt",item.label),value);
    facts.append(group);
  }
  const items=active==="seo" && Array.isArray(row.record.ocorrencias) && row.record.ocorrencias.length
    ? row.record.ocorrencias.filter(item=>item && typeof item.mensagem==="string")
    : active==="seo" ? row.record.problemas.map(mensagem=>({mensagem})) : [];
  $("detail-body").replaceChildren();
  if (active==="pncp") {
    const object=element("section");
    object.className="detail-object";
    object.append(element("h3","Objeto da contratação"),element("p",row.record.objeto));
    $("detail-body").append(object);
  }
  $("detail-body").append(facts);
  if (active==="cve" && row.record.a?.comando_atualizacao) {
    $("detail-body").append(updateBlock(row.record.a.comando_atualizacao));
  }
  if (items.length) {
    const section=element("section");
    const ul=element("ul");
    ul.className="findings";
    const labels={critico:"Crítico",ajuste:"Ajuste",revisao:"Revisão"};
    for (const item of items) {
      const li=element("li");
      const level=Object.hasOwn(labels,item.nivel)?labels[item.nivel]:null;
      if (level) li.append(Object.assign(element("span",level),{className:"finding-level"}));
      li.append(element("strong",item.mensagem));
      if (item.acao) li.append(element("p",item.acao));
      ul.append(li);
    }
    section.append(element("h3","Ocorrências"),ul);
    $("detail-body").append(section);
  }
  $("detail-sheet").showModal();
}

function chartBar(tag, label, count, max, note) {
  const block = element(tag);
  block.className = "bar";
  const text = element("span");
  text.append(element("span",label),element("strong",number.format(count)));
  const progress = Object.assign(element("progress"),{max:Math.max(max,1),value:count});
  progress.setAttribute("aria-hidden","true");
  block.append(text);
  if (note) block.append(Object.assign(element("small",note),{className:"chart-value"}));
  block.append(progress);
  return block;
}

function metricDetails(records) {
  const report=reports.pncp;
  const query=report?.consulta;
  const priced=records.filter(row=>Number.isFinite(row.valor_estimado_brl));
  const leader=rankBuyers(records)[0];
  const scope=query ? [query.uf,date(query.inicio),date(query.fim)].join(" · ") : "PNCP";
  return [
    scope+" · "+(report?.amostra ? "Amostra" : query?.completa===false ? "Coleta parcial" : "Recorte filtrado"),
    "Municípios distintos no recorte: "+new Set(records.map(row=>row.municipio).filter(Boolean)).size,
    priced.length+" com estimativa · "+(records.length-priced.length)+" sem valor informado",
    "Média em reais entre "+priced.length+" publicações com valor informado.",
    leader ? leader.orgao+" · "+leader.total+" de "+records.length+" publicações" : "Nenhum comprador neste recorte."
  ];
}
function renderMetrics(stats,records) {
  const metadata=records && metricDetails(records);
  $("metrics").replaceChildren(...stats.map(([label,value,note],index)=>{
    const div=element("div");
    const amount=element("dd",typeof value==="number"?number.format(value):value);
    if (note) {
      div.className="metric-text";
      amount.append(Object.assign(element("span",note),{className:"sub"}));
    }
    div.append(element("dt",label),amount);
    if (metadata && reports.pncp) {
      div.classList.add("turnable");
      div.style.setProperty("--order",index);
      const button=element("button","↻");
      button.type="button";
      button.setAttribute("aria-label","Detalhes de "+label);
      button.setAttribute("aria-expanded","false");
      const back=element("span",metadata[index]);
      back.className="metric-back";
      back.setAttribute("aria-hidden","true");
      amount.after(button,back);
      button.addEventListener("click",()=>{
        const turned=div.classList.toggle("turned");
        button.setAttribute("aria-expanded",String(turned));
        back.setAttribute("aria-hidden",String(!turned));
        amount.setAttribute("aria-hidden",String(turned));
        button.setAttribute("aria-label",turned ? "Voltar · "+label : "Detalhes de "+label);
      });
    }
    return div;
  }));
}

function renderProcurementCharts(records) {
  const distribution = new Map(["6","8","4"].map(id=>[id,{count:0,estimated:null}]));
  for (const record of records) {
    const category = distribution.get(String(record.modalidade_id));
    if (!category) continue;
    category.count++;
    if (Number.isFinite(record.valor_estimado_brl)) {
      category.estimated = (category.estimated ?? 0) + record.valor_estimado_brl;
    }
  }
  $("modality-chart").replaceChildren(...Array.from(distribution,([id,{count,estimated}])=>{
    const item = element("li");
    const button = chartBar("button",modalities[id],count,records.length,
      estimated===null ? "Sem estimativa informada" : cash(estimated));
    button.type = "button";
    button.disabled = count===0;
    button.setAttribute("aria-pressed",String($("modalidade").value===id));
    button.addEventListener("click",()=>{
      $("modalidade").value = $("modalidade").value===id ? "" : id;
      renderRows();
      $("modalidade").focus();
    });
    item.append(button);
    return item;
  }));
  const buyers = rankBuyers(records).slice(0,5);
  $("buyer-chart").replaceChildren(...buyers.map(({orgao,total})=>chartBar("li",orgao,total,buyers[0].total)));
  $("buyer-chart-empty").hidden=buyers.length>0;
}

function renderRows() {
  const query = $("search").value.trim().toLocaleLowerCase("pt-BR");
  const filter = $("filter").value;
  const modalidade = $("modalidade").value;
  const hideClosed = $("hide-closed").getAttribute("aria-pressed")==="true";
  visible = rows.filter(row=>(filter==="all" || filter===row.kind) &&
    (active!=="pncp" || ((!modalidade || String(row.record.modalidade_id)===modalidade) &&
      (!hideClosed || deadline(row.record.fim_das_propostas).kind!=="closed"))) &&
    row.cells.some(c=>[c.main,c.sub].some(text=>String(text??"").toLocaleLowerCase("pt-BR").includes(query))));
  if (active==="pncp") {
    const records = visible.map(row=>row.record);
    renderProcurementCharts(records);
    renderMetrics(configs.pncp.stats({publicacoes:records}),records);
  }
  $("export").disabled = visible.length === 0;
  $("count").textContent = `${number.format(visible.length)} de ${number.format(rows.length)} registros`;
  const fragment=document.createDocumentFragment();
  for (const row of visible) {
    const tr = element("tr");
    for (const [index,c] of row.cells.entries()) {
      const td = element("td");
      appendValue(td,c.main,c.url);
      if (active==="pncp" && index===0) td.firstElementChild.classList.add("procurement-object");
      if (c.severity) {
        const badge=element("span",severity[c.severity] ?? "Indisponível");
        badge.className="severity-badge";
        badge.dataset.level=c.severity;
        td.append(badge);
      }
      if (c.deadline) {
        const status=deadline(row.record.fim_das_propostas);
        const badge=element("span",status.label);
        badge.className="deadline deadline-"+status.kind;
        td.append(badge);
      }
      if (c.sub) {
        const detail = element("span",c.sub);
        detail.className="sub";
        td.append(detail);
      }
      tr.append(td);
    }
    const actions=element("td");
    actions.className="row-actions";
    const button=Object.assign(element("button","Detalhes"),{type:"button"});
    button.addEventListener("click",()=>openRecord(row));
    actions.append(button);
    const edital=active==="pncp" && safeLink(row.record.edital);
    if (edital) {
      const link=Object.assign(element("a","Abrir no PNCP"),{href:edital,target:"_blank",rel:"noopener noreferrer",className:"official-link"});
      link.setAttribute("aria-label","Abrir no PNCP (nova aba)");
      actions.append(link);
    }
    tr.append(actions);
    fragment.append(tr);
  }
  $("tbody").replaceChildren(fragment);
  if(active==="pncp" && reports.pncp){
    Array.from($("tbody").rows).slice(0,10).forEach((row,i)=>{
      row.classList.add("assemble-row");
      row.style.setProperty("--order",i+3);
    });
  }
  const state = requests[active];
  let message = "";
  if (!visible.length) {
    if (state?.pending) message = "Carregando dados…";
    else if (active === "seo" && !rows.length) message = seoUnavailable;
    else if (!reports[active]) message = "Nenhum relatório disponível.";
    else if (active === "pncp") message = "Nenhuma licitação encontrada para este filtro. Tente limpar a busca ou exibir encerradas.";
    else message = "Nenhum registro encontrado. Tente limpar a busca ou alterar o filtro.";
  }
  $("records-empty").textContent = message;
  $("table-scroll").hidden = !visible.length;
}

function render() {
  const key = location.hash.slice(1);
  const project = Object.hasOwn(configs,key) ? key : "pncp";
  const projectChanged = active!==project;
  active = project;
  document.documentElement.dataset.project = active;
  const config = configs[active], data = reports[active] ?? emptyReports[active];
  for (const link of document.querySelectorAll(".projects a")) {
    if (link.hash === "#" + active) link.setAttribute("aria-current","page");
    else link.removeAttribute("aria-current");
  }
  if ($("detail-sheet").open) $("detail-sheet").close();
  $("project-title").textContent=config.title;
  explainAbbreviations($("description"),config.desc);
  $("records-title").textContent=config.heading;
  for (const project of Object.keys(configs)) {
    $(project+"-form").hidden=project!==active || (project!=="cve" && backendAvailable!==true);
  }
  const publicChoices=publicOptions[active];
  $("public-form").hidden=!publicChoices || backendAvailable!==false;
  if (!$("public-form").hidden) {
    $("public-label").textContent=active==="pncp" ? "Estado (últimos 15 dias)" : "Site auditado";
    $("public-target").replaceChildren(...Object.entries(publicChoices).map(([id,label])=>
      new Option(label,id,false,id===publicSelection[active])));
  }
  $("pncp-filters").hidden=active!=="pncp";
  renderDomain(data.confiabilidade);
  renderStatus();
  if (projectChanged) {
    $("search").value="";
    $("filter").replaceChildren(...Object.entries(config.filters).map(([key,label])=>new Option(label,key)));
  }
  document.querySelector(".overview").hidden=!reports[active];
  if (active!=="pncp") renderMetrics(config.stats(data));
  const headers=element("tr");
  headers.append(...config.columns.map(label=>Object.assign(element("th",label),{scope:"col"})));
  headers.append(Object.assign(element("th","Ações"),{scope:"col"}));
  $("thead").replaceChildren(headers);
  rows=config.rows(data);
  $("generic-breakdown").hidden=active==="pncp";
  $("pncp-charts").hidden=active!=="pncp";
  if (active!=="pncp") {
    $("breakdown-title").textContent=config.breakdown;
    const counts = new Map();
    for (const {kind} of rows) counts.set(kind,(counts.get(kind) ?? 0)+1);
    $("breakdown").replaceChildren(...Object.entries(config.filters).filter(([key])=>key!=="all").map(([key,label])=>{
      const total = counts.get(key) ?? 0;
      const button = chartBar("button",label,total,rows.length);
      button.type = "button";
      button.disabled = total===0;
      button.addEventListener("click",()=>{
        $("filter").value=key;
        renderRows();
        $("filter").focus();
      });
      return button;
    }));
  }
  renderRows();
}

document.querySelector(".skip-link").addEventListener("click",event=>{
  event.preventDefault();
  $("conteudo-principal").focus();
  $("conteudo-principal").scrollIntoView();
});
window.addEventListener("hashchange",()=>{
  if (location.hash==="#conteudo-principal") return;
  render();
  void initializeProject(active);
});
$("search").addEventListener("input",renderRows);
$("filter").addEventListener("change",renderRows);
$("modalidade").replaceChildren(new Option("Todas as modalidades",""),
  ...["6","8","4"].map(id=>new Option(modalities[id],id)));
$("modalidade").addEventListener("change",renderRows);
$("hide-closed").addEventListener("click",event=>{
  const button=event.currentTarget;
  const pressed=button.getAttribute("aria-pressed")==="true";
  button.setAttribute("aria-pressed",String(!pressed));
  renderRows();
});
// O recorte embarcado continua acessível se até o JSON público falhar.
const snapshots = JSON.parse($("pncp-snapshot").textContent);
function lastSample() {
  const uf = backendAvailable ? $("uf").value : publicSelection.pncp;
  const previous = reports.pncp;
  if (previous?.publicacoes.length && previous.consulta?.uf === uf) return previous;
  try {
    const saved = JSON.parse(localStorage.getItem("pncp:"+uf));
    if (saved?.consulta?.uf === uf && configs.pncp.valid(saved) &&
        saved.publicacoes.length && Number.isFinite(Date.parse(saved.gerado_em)) &&
        (!snapshots[uf] || Date.parse(saved.gerado_em) > Date.parse(snapshots[uf].gerado_em))) {
      return saved;
    }
  } catch { /* O navegador pode bloquear o armazenamento local. */ }
  return snapshots[uf] ?? snapshots.SP;
}
$("retry-pncp").addEventListener("click", () => {
  if (backendAvailable) $("pncp-form").requestSubmit();
  else reloadPublic();
});
$("sample-pncp").addEventListener("click", () => {
  const sample = lastSample();
  reports.pncp = {...sample, amostra:true, cache:true, publico:false};
  $("search").value = "";
  $("filter").value = "all";
  $("modalidade").selectedIndex = 0;
  $("hide-closed").setAttribute("aria-pressed","false");
  render();
  $("metrics").scrollIntoView({block:"center"});
});
$("uf").addEventListener("change",renderStatus);

function renderStatus() {
  const state = requests[active] ?? {};
  const data = reports[active];
  const form = $(active+"-form");
  for (const button of form.querySelectorAll('button[type="submit"], #preset-python, #preset-node, #cve-import')) {
    button.disabled=!!state.pending;
  }
  $("public-target").disabled=!!state.pending;
  $("public-form").querySelector("button").disabled=!!state.pending;
  $("loading").hidden=!state.pending;
  const source = data?.publico ? "Dados reais" : data ? (state.fresh && !data.cache ? "Dados ao vivo" : "Cache / última coleta")
    : "Aguardando dados";
  const recovery = active==="pncp" && Boolean(state.error);
  $("pncp-recovery").hidden = !recovery;
  if (recovery) {
    $("sample-pncp").textContent = "Ver última amostra · " + lastSample().consulta.uf;
  }
  if (active==="pncp") $("source").textContent = "PNCP · Licitações TI";
  else explainAbbreviations($("source"),configs[active].source + " · " + source);
  $("source").dataset.status=data ? state.fresh && !data.cache && !data.publico ? "live" : "cache" : "idle";
  $("notice").classList.toggle("feedback",Boolean(state.error));
  $("notice").textContent=[
    state.pending && "Carregando dados…",
    state.error && active==="seo" && data?.resultados.length && seoUnavailable,
    recovery ? "Não foi possível atualizar o PNCP." : state.error || data?.aviso,
    data?.amostra && "Amostra histórica · não representa todas as licitações",
    data?.publico && `Dados reais · Atualizado automaticamente via GitHub Actions em ${timestamp.format(new Date(data.gerado_em))}`,
    data && !data.publico && "Última coleta real: " + timestamp.format(new Date(data.gerado_em)),
    data?.consulta && [data.consulta.uf, date(data.consulta.inicio)+" a "+date(data.consulta.fim)].join(" · "),
    data?.consulta?.completa===false && !data.consulta.falhas?.length && "Parte da consulta atingiu o limite de páginas do PNCP.",
    data?.url_inicial,
    data?.ignorados?.length && `${data.ignorados.length} entradas do manifesto ignoradas.`,
    data?.limite_atingido && "A auditoria atingiu o limite de 20 URLs.",
  ].filter(Boolean).join(" · ");
}

async function runCollection(project, load) {
  if (requests[project]?.pending) return;
  const state = requests[project] = {pending:true};
  if (project===active) {
    renderStatus();
    if (!reports[project]) renderRows();
  }
  try {
    const data = await load();
    if (!data || data.demonstracao===true || !configs[project].valid(data) ||
        !Number.isFinite(Date.parse(data.gerado_em))) {
      throw new Error("A fonte devolveu um relatório inválido.");
    }
    if (project==="pncp" && data.consulta?.uf && data.publicacoes.length) {
      try {
        const sample = {...data, publicacoes:data.publicacoes.slice(0, 3)};
        localStorage.setItem("pncp:"+data.consulta.uf, JSON.stringify(sample));
      } catch { /* A coleta continua válida sem persistência. */ }
    }
    reports[project]=data;
    state.fresh=!data.cache && !data.publico;
  } catch (error) {
    state.error=project==="cve" && error.message==="O manifesto não contém dependências reconhecidas." ? emptyManifest :
      error.name==="TimeoutError" ? "A coleta excedeu o tempo de espera." :
      error instanceof TypeError || error instanceof SyntaxError ? "A fonte de dados está indisponível." : error.message;
  } finally {
    state.pending=false;
    if (project===active) render();
  }
  return state;
}

async function loadPublic(project) {
  const selected=publicSelection[project];
  const response=await fetch(new URL(`data/${project}.json`,document.baseURI),{
    cache:"no-cache",signal:AbortSignal.timeout(12000),
  });
  if (!response.ok) throw new Error("Relatório público ainda indisponível. Aguarde a primeira coleta do GitHub Actions.");
  const report=(await response.json()).relatorios?.[selected];
  if (!report) throw new Error("Ainda não há dados reais publicados para a seleção.");
  return {...report,publico:true,alvo:selected};
}

function collect(project, endpoint, body) {
  return runCollection(project,async()=>{
    if (!await detectBackend()) {
      return project==="cve" ? browserOSV(body) : loadPublic(project);
    }
    const response=await fetch(new URL(endpoint,apiBase),{
      method:body ? "POST" : "GET",
      headers:body ? {"Content-Type":"application/json"} : {},
      body:body ? JSON.stringify(body) : null,
      cache:"no-store",
      signal:AbortSignal.timeout(project==="pncp" ? 15000 : 240000),
    });
    const data=await response.json();
    if (!response.ok) throw new Error(data.error || "A coleta falhou.");
    return data;
  });
}

async function initializeProject(project) {
  await detectBackend();
  if (active!==project) return;
  render();
  if (project==="cve" && !requests.cve) {
    await collect("cve","cve",{pacotes:initialPackages});
  } else if (!backendAvailable && Object.hasOwn(publicOptions,project) && !reports[project]) {
    await runCollection(project,()=>loadPublic(project));
  }
}

function reloadPublic() {
  const project=active;
  const selected=$("public-target").value;
  if (!Object.hasOwn(publicOptions[project] ?? {},selected) || requests[project]?.pending) return;
  publicSelection[project]=selected;
  if (reports[project]?.alvo!==selected) delete reports[project];
  render();
  void runCollection(project,()=>loadPublic(project));
}
$("public-target").addEventListener("change",reloadPublic);
$("public-form").addEventListener("submit",event=>{
  event.preventDefault();
  reloadPublic();
});
$("uf").replaceChildren(..."AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO"
  .split(" ").map(uf=>new Option(uf,uf,false,uf==="SP")));
$("pncp-form").addEventListener("submit",event=>{
  event.preventDefault();
  const params=new URLSearchParams({uf:$("uf").value,dias:$("days").value});
  collect("pncp","licitacoes?"+params);
});

function updatePackageButtons() {
  const entries=$("packages").querySelectorAll(".package");
  $("add-package").disabled=entries.length>=10;
  for (const entry of entries) entry.querySelector("button").disabled=entries.length===1;
}

function addPackage(focus=false, initial={}) {
  const row=element("div");
  row.className="package";
  const name=Object.assign(element("input"),{name:"name",placeholder:"Ex. pandas",required:true,maxLength:200,value:initial.name ?? ""});
  const ecosystem=Object.assign(element("select"),{name:"ecosystem"});
  ecosystem.replaceChildren(new Option("Automático",""),new Option("PyPI"),new Option("npm"));
  ecosystem.value=initial.ecosystem ?? "";
  const version=Object.assign(element("input"),{name:"version",placeholder:"Opcional",maxLength:200});
  for (const [label,input] of [["Pacote",name],["Ecossistema",ecosystem],["Versão instalada",version]]) {
    const field=element("label",label);
    field.append(input);
    row.append(field);
  }
  const remove=Object.assign(element("button","Remover"),{type:"button"});
  remove.addEventListener("click",()=>{
    row.remove();
    updatePackageButtons();
    $("add-package").focus();
  });
  row.append(remove);
  $("packages").append(row);
  updatePackageButtons();
  if (focus) name.focus();
}

for (const initial of initialPackages) addPackage(false,initial);
$("add-package").addEventListener("click",()=>addPackage(true));
$("cve-form").addEventListener("submit",event=>{
  event.preventDefault();
  const pacotes=Array.from($("packages").querySelectorAll(".package"),row=>
    Object.fromEntries(Array.from(row.querySelectorAll("input,select"),field=>[field.name,field.value])));
  collect("cve","cve",{pacotes});
});
const manifestDialog=$("manifest-dialog");
const manifestError=$("manifest-error");
const manifestSubmit=$("manifest-form").querySelector('button[type="submit"]');
$("cve-import").addEventListener("click",()=>{
  manifestError.textContent="";
  manifestDialog.showModal();
});
$("manifest-file").addEventListener("change",async event=>{
  const file=event.target.files[0];
  if (!file) return;
  manifestError.textContent="";
  try {
    if (file.size>96_000) throw new Error("Envie um arquivo de até 96 KB.");
    $("manifest-content").value=await file.text();
    $("manifest-format").value=file.name.toLowerCase().endsWith(".json")?"package.json":"requirements.txt";
    if (!$("manifest-content").value.trim()) manifestError.textContent=emptyManifest;
  } catch (error) {
    manifestError.textContent=error.message;
  }
});
$("manifest-form").addEventListener("submit",async event=>{
  event.preventDefault();
  if (requests.cve?.pending) {
    manifestError.textContent="Aguarde a consulta atual.";
    return;
  }
  const manifesto={formato:$("manifest-format").value,conteudo:$("manifest-content").value};
  if (!manifesto.conteudo.trim()) {
    manifestError.textContent=emptyManifest;
    $("manifest-content").focus();
    return;
  }
  const payload={manifesto};
  if (new TextEncoder().encode(JSON.stringify(payload)).length>131_072) {
    manifestError.textContent="O conteúdo excede o limite de importação.";
    return;
  }
  manifestError.textContent="Consultando dependências…";
  manifestSubmit.disabled=true;
  const result=await collect("cve","cve",payload);
  manifestSubmit.disabled=false;
  if (!result?.error) {
    manifestError.textContent="";
    if (manifestDialog.open) manifestDialog.close();
    return;
  }
  manifestError.textContent=result.error;
  if (manifestDialog.open) manifestSubmit.focus();
});
for (const [id,ecosystem,names] of [
  ["preset-python","PyPI",["pandas","numpy","requests","jupyterlab"]],
  ["preset-node","npm",["next","express","axios","vite"]],
]) {
  $(id).addEventListener("click",()=>collect("cve","cve",{pacotes:names.map(name=>({name,ecosystem}))}));
}

$("seo-form").addEventListener("submit",event=>{
  event.preventDefault();
  collect("seo","seo",{url:$("site-url").value});
});
render();
void initializeProject(active);

function csvCell(value) {
  const raw=String(value??"");
  const safe=/^\s*[=+@-]|^[\t\r\n]/.test(raw) ? "'" + raw : raw;
  return '"' + safe.replaceAll('"','""') + '"';
}

$("export").addEventListener("click",()=>{
  const csv=[configs[active].columns,...visible.map(row=>row.cells.map(c=>[c.main,c.sub].filter(v=>v!=null).join(" · ")))]
    .map(line=>line.map(csvCell).join(";")).join("\r\n");
  const url=URL.createObjectURL(new Blob(["\ufeff",csv],{type:"text/csv;charset=utf-8"}));
  Object.assign(element("a"),{href:url,download:`observatorio-${active}.csv`}).click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
});

if (loopback && location.pathname.startsWith("/observatorio/") && location.port!=="8765") {
  $("office").hidden=false;
  $("office-link").hidden=false;
  $("office-status").textContent="Consultando o Habblaud…";
  let refreshing=false;
  async function refreshOffice() {
    if (document.hidden || refreshing) return;
    refreshing=true;
    try {
      const response=await fetch("/api/mod/summary",{cache:"no-store",signal:AbortSignal.timeout(5000)});
      if (!response.ok) throw new Error();
      const data=await response.json();
      if (!Number.isInteger(data.agents) || !Number.isInteger(data.working) || !Array.isArray(data.waiting)) throw new Error();
      $("office-status").textContent=data.agents ? "Agentes reais neste momento." : "Nenhum agente real presente.";
      $("office-metrics").replaceChildren(...[
        ["Presentes",data.agents],["Trabalhando",data.working],["Aguardando",data.waiting.length]
      ].map(([label,value])=>{
        const metric=element("div");
        metric.append(element("dt",label),element("dd",number.format(value)));
        return metric;
      }));
    } catch {
      $("office-status").textContent="Resumo do escritório indisponível.";
      $("office-metrics").replaceChildren();
    } finally {
      refreshing=false;
    }
  }
  refreshOffice();
  let officeTimer=setInterval(refreshOffice,10000);
  document.addEventListener("visibilitychange",()=>{
    clearInterval(officeTimer);
    if(!document.hidden){
      refreshOffice();
      officeTimer=setInterval(refreshOffice,10000);
    }
  });
}
